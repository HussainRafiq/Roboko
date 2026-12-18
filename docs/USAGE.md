# Usage

## The workflow

1. **Create a project**: name, application URL, test account.
2. **Give context**: upload requirement documents, and write a guide such as *"Work only in the Demo workspace. Never send messages."*
3. **Generate** the plan and test cases. Read them; edit or delete what is wrong.
4. **Run**. First runs use AI and record. Later runs replay.
5. **Review** inconclusive and failed results, and correct wrong verdicts so Roboko learns.
6. **Audit** and **sign off**.

## Web UI

| Tab | Purpose |
|---|---|
| Overview | Pass rate, trend, release readiness, traceability |
| Requirements & plan | Documents, guide, scope, exit criteria, safety options |
| Test cases | Create, edit, filter and run cases; Gherkin import and export |
| Runs | Start runs; steps and screenshots; teach the correct verdict |
| Defects | Lifecycle, steps to reproduce, evidence |
| Audits | Accessibility, performance, security and UI findings |
| Sign-off | Exit criteria and GO / NO-GO history |
| Settings | Project, credentials, roles, model |

**Autopilot** does the whole cycle: writes cases if there are none, runs them, audits and records a decision.

## Command line

```bash
roboko project-create shop --url https://staging.example.com --username qa@example.com --password '...'
roboko add-doc shop requirements.pdf
roboko guide shop "Use the test store only. Never place real orders."
roboko plan shop --generate
roboko generate shop --max-cases 20
roboko run shop                          # replay what is recorded, AI for the rest
roboko run shop --test-type smoke --base-url https://prod.example.com
roboko audit shop --pages /,/login
roboko defects shop
roboko feedback 42 passed "An empty list is correct here"
roboko lessons shop
roboko signoff shop --uat-approve "Name"
```

`run` exits with code 1 when a test fails and `signoff` exits 1 on NO-GO, so both work as CI gates.

Other commands: `autopilot`, `discover`, `import-feature`, `export-feature`, `strategy`, `set-llm`, `models`, `analytics`, `allow-data-changes`, `exclude-run`, `project-list`. Use `roboko <command> --help`.

## Writing test cases yourself

**Plain steps** (the AI follows them), or a **keyword script** that needs no AI:

```text
Open "/login"
Type "{{username}}" into textbox "Username"
Type "{{password}}" into textbox "Password"
Click button "Login"
Expect text "Welcome"
```

**Data rows** run one case with several inputs; refer to values as `{{email}}`. Each row keeps its own recording.

**Built-in values:** `{{today}}`, `{{today_day}}`, `{{today_medium}}` (`2 Dec 2026`), `{{today_long}}` (`2 December 2026`), `{{today_us}}` (`December 2, 2026`), `{{tomorrow}}`, `{{tomorrow_medium}}`, `{{tomorrow_long}}`, `{{tomorrow_us}}`, `{{month_year}}`, `{{year}}`, `{{week_range}}` (`30 Nov – 6 Dec 2026`), `{{week_range_hyphen}}` (`30 Nov - 6 Dec 2026`), and `{{week_range_em}}` (`30 Nov — 6 Dec 2026`). Recorded checks replace the current week and these English dates, so a replay the next week still matches.

**API cases** call the backend directly:

```json
{"requests": [{"method": "GET", "url": "/health", "expect_status": 200}]}
```

## Results

| Status | Meaning |
|---|---|
| passed | The checks held |
| failed | The application misbehaved (a defect is opened) |
| error | The tool could not complete the test |
| inconclusive | The tester and the reviewer disagree; a person should look |
| skipped | Not run, for example because it would change data |

## Data-changing tests

They are skipped until you allow them:

```bash
roboko allow-data-changes shop        # --off to undo
```

Use a test workspace. Records the tester creates should start with the `test_prefix` (default `ROBOKO TEST`); only records showing it may be deleted by the automatic cleanup. Check afterwards.
