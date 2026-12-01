"""Built-in audit checks. All are passive: they observe the page and never attack it."""

from __future__ import annotations

from urllib.parse import urljoin, urlparse

import httpx

from .base import AuditContext, Check, Finding, register_check

AXE_SEVERITY = {"critical": "critical", "serious": "major", "moderate": "minor", "minor": "trivial"}


@register_check
class AccessibilityCheck(Check):
    """WCAG automated rules via axe-core (covers alt text, contrast, labels, ARIA, ...).
    Keyboard and screen-reader flows still need human review."""

    category = "accessibility"

    def run(self, ctx: AuditContext):
        return [
            Finding("accessibility", v["id"], AXE_SEVERITY.get(v["impact"], "minor"), ctx.url,
                    f'{v["help"]} ({v["nodes"]} element(s))', v["helpUrl"])
            for v in ctx.inspector.run_axe()
        ]


@register_check
class PerformanceCheck(Check):
    category = "performance"

    def run(self, ctx: AuditContext):
        timing = ctx.inspector.evaluate(
            """const n = performance.getEntriesByType('navigation')[0]; if (!n) return null;
            const res = performance.getEntriesByType('resource');
            return {ttfb: n.responseStart, load: n.loadEventEnd, dcl: n.domContentLoadedEventEnd,
                    bytes: res.reduce((a, r) => a + (r.transferSize || 0), 0),
                    slow: res.filter(r => r.duration > 2000).map(r => r.name).slice(0, 5)};"""
        )
        if not timing:
            return []
        targets = {"load_ms": 3000, "ttfb_ms": 800, "page_kb": 3000, **ctx.targets}
        out = []
        if timing["load"] > targets["load_ms"]:
            out.append(Finding("performance", "slow-load", "major", ctx.url,
                               f'Load {timing["load"]:.0f}ms exceeds target {targets["load_ms"]}ms'))
        if timing["ttfb"] > targets["ttfb_ms"]:
            out.append(Finding("performance", "slow-ttfb", "minor", ctx.url,
                               f'TTFB {timing["ttfb"]:.0f}ms exceeds target {targets["ttfb_ms"]}ms'))
        if timing["bytes"] / 1024 > targets["page_kb"]:
            out.append(Finding("performance", "heavy-page", "minor", ctx.url,
                               f'Page weight {timing["bytes"] / 1024:.0f}KB exceeds {targets["page_kb"]}KB'))
        if timing["slow"]:
            out.append(Finding("performance", "slow-requests", "minor", ctx.url,
                               "Requests over 2s", ", ".join(timing["slow"])))
        return out


HEADERS = {
    "content-security-policy": ("missing-csp", "minor", "No Content-Security-Policy header (XSS defense in depth)"),
    "x-content-type-options": ("missing-nosniff", "minor", "No X-Content-Type-Options: nosniff"),
    "referrer-policy": ("missing-referrer-policy", "trivial", "No Referrer-Policy header"),
}


@register_check
class SecurityCheck(Check):
    """Passive security hygiene: HTTPS, headers, cookie flags, mixed content.
    Active attacks (SQLi/XSS fuzzing) are intentionally NOT done; they need explicit authorisation."""

    category = "security"

    def run(self, ctx: AuditContext):
        out, parsed = [], urlparse(ctx.url)
        https = parsed.scheme == "https"
        if not https and parsed.hostname not in ("localhost", "127.0.0.1"):
            out.append(Finding("security", "no-https", "critical", ctx.url, "Page is served over HTTP, not HTTPS"))
        try:
            headers = {k.lower(): v for k, v in httpx.get(ctx.url, follow_redirects=True, timeout=20).headers.items()}
        except httpx.HTTPError:
            headers = None
        if headers is not None:
            for name, (rule, sev, msg) in HEADERS.items():
                if name not in headers:
                    out.append(Finding("security", rule, sev, ctx.url, msg))
            csp = headers.get("content-security-policy", "")
            if "x-frame-options" not in headers and "frame-ancestors" not in csp:
                out.append(Finding("security", "clickjacking", "minor", ctx.url,
                                   "No X-Frame-Options / frame-ancestors (clickjacking protection)"))
            if https and "strict-transport-security" not in headers:
                out.append(Finding("security", "missing-hsts", "minor", ctx.url, "No Strict-Transport-Security header"))
        for c in ctx.inspector.cookies():
            if https and not c.get("secure"):
                out.append(Finding("security", "cookie-not-secure", "major", ctx.url, f'Cookie "{c["name"]}" lacks Secure flag'))
            if not c.get("httpOnly") and any(k in c["name"].lower() for k in ("sess", "auth", "token", "sid")):
                out.append(Finding("security", "cookie-not-httponly", "major", ctx.url,
                                   f'Session-like cookie "{c["name"]}" lacks HttpOnly'))
        if https:
            mixed = ctx.inspector.evaluate(
                "return performance.getEntriesByType('resource').map(r => r.name).filter(n => n.startsWith('http:')).slice(0, 5)")
            if mixed:
                out.append(Finding("security", "mixed-content", "major", ctx.url, "HTTP resources on an HTTPS page", ", ".join(mixed)))
        return out


@register_check
class UIHealthCheck(Check):
    """Console errors, broken links/images, missing title/viewport meta."""

    category = "ui"

    def run(self, ctx: AuditContext):
        out = []
        for msg in ctx.inspector.console_errors()[:5]:
            out.append(Finding("ui", "console-error", "minor", ctx.url, "Browser console error", msg[:300]))
        info = ctx.inspector.evaluate(
            """return {title: document.title, vp: !!document.querySelector('meta[name=viewport]'),
              imgs: [...document.images].filter(i => i.complete && i.naturalWidth === 0).map(i => i.src).slice(0, 5),
              links: [...new Set([...document.querySelectorAll('a[href]')].map(a => a.href))].slice(0, 40)};""")
        if not info["title"].strip():
            out.append(Finding("ui", "missing-title", "minor", ctx.url, "Page has no <title>"))
        if not info["vp"]:
            out.append(Finding("ui", "no-viewport-meta", "minor", ctx.url, "No viewport meta tag (poor mobile rendering)"))
        for src in info["imgs"]:
            out.append(Finding("ui", "broken-image", "minor", ctx.url, "Broken image", src))
        origin = urlparse(ctx.url).netloc
        with httpx.Client(follow_redirects=True, timeout=15) as client:
            for href in info["links"]:
                if urlparse(href).scheme not in ("http", "https") or urlparse(href).netloc != origin:
                    continue
                try:
                    status = client.get(urljoin(ctx.url, href)).status_code
                except httpx.HTTPError:
                    status = 599
                if status >= 400:
                    out.append(Finding("ui", "broken-link", "major", ctx.url, f"Link returns HTTP {status}", href))
        return out


@register_check
class ResponsiveCheck(Check):
    """Horizontal overflow (content wider than the screen) at each viewport."""

    category = "ui"
    per_viewport = True

    def run(self, ctx: AuditContext):
        wide = ctx.inspector.evaluate(
            "return document.documentElement.scrollWidth - window.innerWidth")
        if wide and wide > 4:
            return [Finding("ui", f"overflow-{ctx.viewport}", "minor", ctx.url,
                            f"Horizontal scroll at {ctx.viewport}: content {wide}px wider than screen")]
        return []
