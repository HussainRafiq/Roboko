# Security Policy

## Reporting a vulnerability

**Please do not open a public issue.** Use
[private vulnerability reporting](https://github.com/HussainRafiq/Roboko/security/advisories/new).

Include what you found, how to reproduce it, the impact, and the version or commit. Never include real passwords,
API keys or other people's data.

We aim to acknowledge within 7 days and to agree on a fix and disclosure date with you. Please allow time for a fix
before publishing. We are glad to credit you.

## Supported versions
The project is pre-1.0: only the latest `main` receives fixes.

## Known design limits (not vulnerabilities by themselves)
Understand these before using Roboko:

- The web UI and API have **no authentication**. They are meant for `127.0.0.1`. Host and origin checks reduce attacks
  from web pages but do not replace a login. Never expose the port to an untrusted network.
- Test credentials are stored **unencrypted** in the local database.
- Screenshots in the data folder may contain private information from the tested application.
- Page text and screenshots are sent to the configured model provider.
- Content of a tested page is read by the AI and could try to steer it (prompt injection). The click guards limit, but
  cannot remove, that risk. Test only applications you trust, with test accounts.

## Safe use
Test only systems you own or are authorised to test. The security audit is passive; do not turn this project into an
attack tool.
