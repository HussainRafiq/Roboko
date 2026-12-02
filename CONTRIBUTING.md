# Contributing to Roboko

Thank you for being here. Code, documentation, bug reports, ideas and testing on your own platform all count.
By taking part you agree to our [Code of Conduct](CODE_OF_CONDUCT.md).

## Ways to help
- **Report a bug** or **suggest a feature** with the [issue forms](../../issues/new/choose).
- **Pick an issue** labelled `good first issue` or `help wanted`, or something from the [roadmap](docs/ROADMAP.md).
- **Review pull requests** and answer questions.
- **Security problems:** never in a public issue. Follow [SECURITY.md](SECURITY.md).

## Before you code
1. Search existing issues and pull requests.
2. For anything bigger than a small fix, open an issue first and agree on the approach.
3. Comment on an issue to say you are working on it. If it goes quiet for two weeks, others may pick it up.

## Development setup

```bash
# Fork on GitHub, then:
git clone https://github.com/<you>/Roboko.git
cd Roboko
git remote add upstream https://github.com/HussainRafiq/Roboko.git
./setup.sh --no-start            # Windows: powershell -ExecutionPolicy Bypass -File setup.ps1 -NoStart
```

Run the checks (no API key needed):

```bash
pytest
ruff check src tests
```

## Workflow

We use the standard fork-and-pull-request flow.

1. Branch from an up-to-date `main`: `git switch -c fix/short-description` (`feat/`, `fix/`, `docs/`, `test/`, `refactor/`, `chore/`).
2. Make one focused change. Add or update tests and docs.
3. Commit using [Conventional Commits](https://www.conventionalcommits.org/): `fix: keep one recording per data row`.
4. Sign off each commit (`git commit -s`). This states you agree to the
   [Developer Certificate of Origin](https://developercertificate.org/): you have the right to submit the work under the project's license.
5. Rebase on `main`, push to your fork and open a pull request using the template.

## What we check in review
- CI passes and the change has tests. A bug fix includes a test that fails without it.
- It follows the [architecture rules](docs/ARCHITECTURE.md#design-rules).
- No secrets, personal data, private URLs or screenshots from real systems.
- Safety is not weakened. Changes to click guards, data changes, credentials or the server's protections need a clear explanation and a maintainer's explicit approval.
- A change that fixes one application must not assume things about all applications.
- User-facing changes update the docs and [CHANGELOG.md](CHANGELOG.md).

## Pull request etiquette
- Keep them small; large ones wait longer.
- We aim to respond within a week. A friendly ping after that is welcome.
- Resolve review comments or explain why not. Disagreement is fine; be kind.
- One approval from a maintainer is required. Maintainers squash-merge.
- AI-assisted contributions are welcome. You are responsible for understanding and testing what you submit.

## Code style
Python 3.10+, type hints on public functions, short docstrings that explain *why*. `ruff` is the source of truth for linting. Prefer small modules with one responsibility.

## Recipes
See [extension points](docs/ARCHITECTURE.md#extension-points). Test with the doubles in `tests/conftest.py` (`FakePage`, `ScriptedLLM`).

## License
Contributions are licensed under the [MIT License](LICENSE).
