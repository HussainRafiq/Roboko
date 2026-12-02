"""Selenium implementation of `Page` (Chrome)."""

from __future__ import annotations

import os
import time
from pathlib import Path
from urllib.parse import urlparse

from selenium import webdriver
from selenium.common.exceptions import (
    ElementClickInterceptedException,
    NoSuchElementException,
    WebDriverException,
)
from selenium.webdriver.chrome.service import Service as ChromeService
from selenium.webdriver.common.actions.action_builder import ActionBuilder
from selenium.webdriver.common.by import By
from selenium.webdriver.common.keys import Keys
from selenium.webdriver.support.ui import Select

from .base import BrowserInspector, Page, StepError

HELPERS_JS = r"""
const SEL = 'a,button,input,select,textarea,summary,[role=button],[role=link],[role=checkbox],'
  + '[role=tab],[role=menuitem],[role=textbox],[role=radio],[role=switch],[role=option],[role=combobox],'
  + '[flt-tappable],[onclick],[contenteditable=true]';
const visible = e => { const r = e.getBoundingClientRect(), s = getComputedStyle(e);
  return r.width > 0 && r.height > 0 && s.visibility !== 'hidden' && s.display !== 'none'; };
const roleOf = e => {
  const r = e.getAttribute('role'); if (r) return r;
  const t = e.tagName.toLowerCase(), ty = (e.getAttribute('type') || 'text').toLowerCase();
  if (t === 'a') return e.hasAttribute('href') ? 'link' : '';
  if (t === 'button' || t === 'summary') return 'button';
  if (t === 'select') return 'combobox'; if (t === 'textarea') return 'textbox';
  if (t === 'input') {
    if (['checkbox', 'radio'].includes(ty)) return ty;
    if (['submit', 'button', 'reset', 'image'].includes(ty)) return 'button';
    return ['text', 'email', 'search', 'tel', 'url', 'password', 'number'].includes(ty) ? 'textbox' : '';
  }
  return '';
};
const nameOf = e => {
  const a = e.getAttribute('aria-label'); if (a) return a.trim().replace(/\s+/g, ' ');
  const lb = e.getAttribute('aria-labelledby');
  if (lb) { const s = lb.split(/\s+/).map(i => document.getElementById(i)).filter(Boolean)
    .map(n => n.innerText).join(' ').trim(); if (s) return s.replace(/\s+/g, ' '); }
  if (e.id) { const l = document.querySelector('label[for="' + CSS.escape(e.id) + '"]');
    if (l && l.innerText.trim()) return l.innerText.trim().replace(/\s+/g, ' '); }
  const wl = e.closest('label'); if (wl && wl.innerText.trim()) return wl.innerText.trim().replace(/\s+/g, ' ');
  const t = e.tagName.toLowerCase(), ty = (e.getAttribute('type') || '').toLowerCase();
  if (t === 'input' && ['submit', 'button', 'reset'].includes(ty)) return (e.value || '').trim();
  if (['a', 'button', 'summary'].includes(t) || ['button', 'link', 'tab', 'menuitem'].includes(e.getAttribute('role')))
    return (e.innerText || '').trim().replace(/\s+/g, ' ');
  const hint = (e.getAttribute('placeholder') || e.getAttribute('title') || e.getAttribute('name') || '').trim();
  if (hint || t === 'input' || t === 'textarea' || t === 'select') return hint;
  // segmented buttons, chips and Flutter nodes often carry their label only as inner text
  return (e.innerText || e.textContent || '').trim().replace(/\s+/g, ' ').slice(0, 120);
};
"""

FIND_ROLE_JS = HELPERS_JS + """
const [role, name] = arguments;
for (const e of document.querySelectorAll(SEL)) {
  if (visible(e) && roleOf(e) === role && nameOf(e) === name) return e;
}
return null;
"""

SNAPSHOT_JS = HELPERS_JS + """
const MAX = arguments[0];
document.querySelectorAll('[data-tp-idx]').forEach(e => e.removeAttribute('data-tp-idx'));
const out = []; let i = 0;
for (const e of document.querySelectorAll(SEL)) {
  if (i >= MAX) break; if (!visible(e) || e.tagName === 'FLT-SEMANTICS-PLACEHOLDER') continue;
  e.setAttribute('data-tp-idx', i);
  const type = (e.getAttribute('type') || '').toLowerCase();
  out.push({ i, tag: e.tagName.toLowerCase(), type, role: roleOf(e), label: nameOf(e),
    text: (e.innerText || (type === 'password' ? '' : e.value) || '').trim().replace(/\\s+/g, ' ').slice(0, 80),
    selected: ['aria-selected','aria-checked','aria-pressed','aria-current'].some(a => e.getAttribute(a) === 'true'),
    name: e.getAttribute('name') || '', id: e.id || '', placeholder: e.getAttribute('placeholder') || '',
    aria: e.getAttribute('aria-label') || '', testid: e.getAttribute('data-testid') || '',
    href: e.tagName === 'A' ? (e.getAttribute('href') || '') : '', disabled: !!e.disabled });
  i++;
}
return { url: location.href, title: document.title, elements: out,
         text: (document.body.innerText || '').slice(0, 1500) };
"""

SIGNATURE_JS = """
return [...document.querySelectorAll('a,button,input,[role]')]
  .map(e => (e.getAttribute('aria-label') || e.textContent || '').slice(0, 40)).join('|')
  + '#' + (document.body.innerText || '').length + '#' + document.querySelectorAll('[role=progressbar]').length;
"""

KEYS = {"ENTER": Keys.ENTER, "TAB": Keys.TAB, "ESCAPE": Keys.ESCAPE, "ESC": Keys.ESCAPE}


BROWSERS = ("chrome", "firefox", "edge")


def make_browser(name: str = "chrome", headless: bool = True, window: str = "1366,900"):
    """Selenium Manager downloads the matching driver automatically."""
    name = name.lower()
    if name not in BROWSERS:
        raise ValueError(f"Unsupported browser {name!r}. Choose from {BROWSERS}")
    width, height = window.split(",")
    if name == "firefox":
        opts = webdriver.FirefoxOptions()
        if headless:
            opts.add_argument("-headless")
        driver = webdriver.Firefox(options=opts)
        driver.set_window_size(int(width), int(height))
        return driver
    opts = webdriver.ChromeOptions() if name == "chrome" else webdriver.EdgeOptions()
    if headless:
        opts.add_argument("--headless=new")
    for arg in ("--no-sandbox", "--disable-dev-shm-usage", f"--window-size={window}"):
        opts.add_argument(arg)
    opts.set_capability("goog:loggingPrefs", {"browser": "SEVERE"})
    if name == "edge":
        return webdriver.Edge(options=opts)
    if os.environ.get("CHROME_BIN"):  # e.g. Chromium in Docker or a portable install
        opts.binary_location = os.environ["CHROME_BIN"]
    driver = os.environ.get("CHROMEDRIVER")
    return webdriver.Chrome(options=opts, service=ChromeService(driver) if driver else None)


def make_chrome(headless: bool = True, window: str = "1366,900"):
    return make_browser("chrome", headless, window)


class SeleniumPage(Page, BrowserInspector):
    def __init__(self, driver, *, timeout: float = 40, settle: float = 0.4, max_elements: int = 80,
                 ready_timeout: float = 40):
        self.driver, self.timeout, self.settle, self.max_elements = driver, timeout, settle, max_elements
        self.ready_timeout = ready_timeout

    def _find(self, target: dict):
        locs = []
        if target.get("idx") is not None:
            locs.append({"by": "css", "value": f'[data-tp-idx="{target["idx"]}"]'})
        locs += target.get("locators", [])
        deadline = time.time() + self.timeout
        while True:
            for loc in locs:
                try:
                    if loc["by"] == "role":
                        el = self.driver.execute_script(FIND_ROLE_JS, loc["role"], loc["name"])
                        if el is not None:
                            return el
                        continue
                    by = By.XPATH if loc["by"] == "xpath" else By.CSS_SELECTOR
                    for el in self.driver.find_elements(by, loc["value"]):
                        if el.is_displayed():
                            return el
                except WebDriverException:
                    continue
            if time.time() > deadline:
                raise StepError(f"Element not found with any locator: {locs}")
            time.sleep(0.25)

    def reset(self):
        parsed = urlparse(self.driver.current_url)
        origin = f"{parsed.scheme}://{parsed.netloc}" if parsed.scheme in ("http", "https") else ""
        if origin:
            try:
                self.driver.execute_script("localStorage.clear(); sessionStorage.clear();")
            except WebDriverException:
                pass
        self.driver.delete_all_cookies()
        self.driver.get("about:blank")
        if origin and hasattr(self.driver, "execute_cdp_cmd"):  # Chromium: also IndexedDB, caches, workers
            self.driver.execute_cdp_cmd("Storage.clearDataForOrigin", {"origin": origin, "storageTypes": "all"})
            self.driver.execute_cdp_cmd("Network.clearBrowserCookies", {})

    def goto(self, url):
        self.driver.get(url)
        time.sleep(self.settle)
        self.snapshot()  # waits out splash screens, so replayed steps find their elements

    def snapshot(self):
        self._enable_semantics()
        snap = self.driver.execute_script(SNAPSHOT_JS, self.max_elements)
        deadline = time.time() + self.ready_timeout
        while not snap["elements"] and time.time() < deadline and self._still_loading():
            time.sleep(1)  # SPA / Flutter splash screen: wait for the app instead of judging a blank page
            self._enable_semantics()
            snap = self.driver.execute_script(SNAPSHOT_JS, self.max_elements)
        return snap

    def _enable_semantics(self) -> None:
        """Flutter draws on a canvas and exposes roles/labels only after its hidden placeholder is clicked."""
        self.driver.execute_script(
            "const p = document.querySelector('flt-semantics-placeholder'); if (p) p.click();")

    def _still_loading(self) -> bool:
        """True while the page looks like an unfinished app."""
        return bool(self.driver.execute_script(
            "return !!document.querySelector('flt-semantics-placeholder, flutter-view, flt-glass-pane')"
            " || !!document.querySelector('script[src*=flutter]')"
            " || document.readyState !== 'complete' || (document.body.innerText || '').trim().length < 5;"))

    def click(self, target):
        el = self._find(target)
        self.driver.execute_script("arguments[0].scrollIntoView({block:'center'})", el)
        try:
            el.click()
        except ElementClickInterceptedException:
            self.driver.execute_script("arguments[0].click()", el)
        time.sleep(self.settle)

    def type_text(self, target, text):
        el = self._find(target)
        try:
            el.clear()
        except WebDriverException:
            pass
        # Click to focus, then type into whatever is really focused. Canvas apps (Flutter) expose a
        # non-editable semantics node and move focus to a hidden input; keys sent to the node are lost
        # (and Ctrl+A would select the whole page).
        try:
            el.click()
        except WebDriverException:
            pass
        time.sleep(0.2)
        focused = self.driver.switch_to.active_element
        box = focused if focused.tag_name in ("input", "textarea") else el
        box.send_keys(Keys.CONTROL, "a", Keys.BACKSPACE)
        box.send_keys(text)

    def select(self, target, option):
        sel = Select(self._find(target))
        try:
            sel.select_by_visible_text(option)
        except NoSuchElementException:
            sel.select_by_value(option)

    def press(self, key):
        self.driver.switch_to.active_element.send_keys(KEYS.get(key.upper(), key))
        time.sleep(self.settle)

    def visible_text(self):
        return self.driver.find_element(By.TAG_NAME, "body").text

    def current_url(self):
        return self.driver.current_url

    def screenshot(self, path):
        self.driver.save_screenshot(path)

    def close(self):
        self.driver.quit()

    # ---- BrowserInspector
    def evaluate(self, script, *args):
        return self.driver.execute_script(script, *args)

    def set_viewport(self, width, height):
        self.driver.set_window_size(width, height)
        time.sleep(0.3)

    def cookies(self):
        return self.driver.get_cookies()

    def console_errors(self):
        try:
            return [e["message"] for e in self.driver.get_log("browser")]
        except Exception:  # only Chromium exposes browser logs
            return []

    def run_axe(self):
        import axe_selenium_python

        src = (Path(axe_selenium_python.__file__).parent / "node_modules" / "axe-core" / "axe.min.js")
        self.driver.execute_script(src.read_text(encoding="utf-8"))
        result = self.driver.execute_async_script(
            "const done = arguments[arguments.length - 1]; axe.run().then(r => done(r.violations));"
        )
        return [{"id": v["id"], "impact": v.get("impact") or "minor", "help": v["help"],
                 "helpUrl": v["helpUrl"], "nodes": len(v["nodes"])} for v in result]

    def wait_until_stable(self, quiet: float = 1.0, timeout: float = 8) -> None:
        """Poll the visible controls and text until unchanged for `quiet` seconds (or give up)."""
        deadline, last, since = time.time() + timeout, None, time.time()
        while time.time() < deadline:
            try:
                now = self.driver.execute_script(SIGNATURE_JS)
            except WebDriverException:
                now = None
            if now != last:
                last, since = now, time.time()
            elif now is not None and time.time() - since >= quiet:
                return
            time.sleep(0.4)

    def hover_at(self, x, y):
        actions = ActionBuilder(self.driver)
        actions.pointer_action.move_to_location(int(x), int(y))
        actions.perform()
        time.sleep(1.5)  # tooltips appear after a delay

    def click_at(self, x, y):
        hit = self.driver.execute_script(
            "const e = document.elementFromPoint(arguments[0], arguments[1]);"
            "if (!e) return false; e.focus && e.focus(); e.click(); return true;", int(x), int(y))
        if not hit:
            raise StepError(f"Nothing to click at ({x}, {y})")
        time.sleep(self.settle)
