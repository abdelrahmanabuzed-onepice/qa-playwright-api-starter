# QA Playwright & API Automation Starter

[![Python 3.9+](https://img.shields.io/badge/Python-3.9%2B-blue.svg?logo=python&logoColor=white)](https://www.python.org/)
[![FastAPI](https://img.shields.io/badge/FastAPI-0.115%2B-009688.svg?logo=fastapi&logoColor=white)](https://fastapi.tiangolo.com/)
[![Playwright](https://img.shields.io/badge/Playwright-Chromium_E2E-2EAD33.svg?logo=playwright&logoColor=white)](https://playwright.dev/python/)
[![CI](https://img.shields.io/badge/CI-GitHub_Actions-2088FF.svg?logo=githubactions&logoColor=white)](.github/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/License-MIT-green.svg)](LICENSE)
[![3-in-1 Starter Kit](https://img.shields.io/badge/Gumroad-3--in--1_Starter_Bundle_%2424-ff90e8?logo=gumroad&logoColor=black)](https://abuzed17.gumroad.com/l/fastapi-obsidian-hud-playwright-qa-starter-bundle)

> **3-in-1 Commercial Starter Bundle:** Get `QA Playwright & API Starter` + `NetSentinel Command` + `LocalAI Bench Studio` packaged with commercial license & quickstart on **[Gumroad](https://abuzed17.gumroad.com/l/fastapi-obsidian-hud-playwright-qa-starter-bundle)**.

A self-contained, portfolio-ready **QA Automation & API Testing** starter project combining:
- A lightweight **FastAPI + SQLite (WAL)** bug & triage tracker (`app/server.py`) bound to `127.0.0.1` by default (loopback QA SUT — do not expose unauthenticated on `0.0.0.0`) with pagination, search/status/severity filtering, XXE-hardened JUnit XML import, formula-safe CSV/Markdown/SARIF/JSON exports, and responsive dark-mode UI (`app/templates/index.html`)
- **REST API integration tests** via `httpx` (`tests/test_api.py`) covering CRUD, bulk triage, JUnit XML import, pagination/filtering, 422 validation edge cases, redaction-before-limit checks, and 404/403 security boundaries
- **Headless Chromium E2E UI tests** via `Playwright` (`tests/test_ui_playwright.py`) covering desktop & mobile (`390x844`) viewports, pagination controls, persistence across reload, debounced search + status/severity filtering, and API/stats error banner validation
- Automated **pytest** execution producing both **JUnit XML** (`reports/junit.xml`) and a standalone **HTML test report** (`reports/report.html`)

## Screenshots

### Desktop Bug & Triage Tracker (`1280x800`)
![QA Bug Tracker Desktop UI](docs/screenshots/tracker_desktop.png)

### Mobile Responsive UI (`390x844`)
![QA Bug Tracker Mobile UI](docs/screenshots/tracker_mobile.png)

---

## Architecture

```mermaid
flowchart LR
    subgraph Tests ["Pytest Suite"]
        API["tests/test_api.py\n(httpx REST checks)"]
        UI["tests/test_ui_playwright.py\n(Chromium Desktop & 390x844 Mobile)"]
        Hooks["tests/conftest.py\n(app_server fixture + HTML report hook)"]
    end

    subgraph SUT ["System Under Test (Ephemeral Localhost)"]
        Uvicorn["Uvicorn ASGI Server\n(127.0.0.1:ephemeral)"]
        FastAPI["FastAPI App (app/server.py)\n/health | / | /api/bugs"]
        SQLite[("SQLite WAL DB\n(tmp_path/qa_test.sqlite)")]
    end

    subgraph Artifacts ["Generated Reports (gitignored)"]
        JUnit["reports/junit.xml"]
        HTML["reports/report.html"]
    end

    Hooks -->|Starts per test| Uvicorn --> FastAPI --> SQLite
    API -->|HTTP requests| FastAPI
    UI -->|Playwright Chromium| FastAPI
    Hooks -->|Session finish| HTML
    Tests -->|--junitxml| JUnit
```

---

## Project Structure

```text
qa-playwright-api-starter/
├── .github/
│   └── workflows/
│       └── ci.yml                # GitHub Actions CI (Python 3.11 + Chromium + JUnit/HTML artifacts)
├── app/
│   ├── __init__.py
│   ├── server.py                 # FastAPI REST API + SQLite WAL + CSV/MD/SARIF/JSON exports + JUnit XML import
│   └── templates/
│       └── index.html            # Responsive dark-mode Bug & Triage UI (pagination, debounced search, exports)
├── docs/screenshots/             # Desktop & Mobile Playwright Chromium screenshots
├── tests/
│   ├── conftest.py               # Ephemeral localhost uvicorn fixture + standalone HTML report hook
│   ├── test_api.py               # REST API CRUD, bulk triage, JUnit import, exports, 422/404/403 guards
│   └── test_ui_playwright.py     # Chromium E2E tests (`@pytest.mark.e2e`, desktop + 390x844 mobile viewport)
├── CHANGELOG.md
├── LICENSE                       # MIT License
├── pyproject.toml                # Packaging manifest (`app/templates` included)
├── pytest.ini
├── requirements.txt
├── README.md
└── .gitignore
```

## API & Export Endpoints (`app/server.py`)

- `GET /health` — Health check (`{"status": "ok"}`)
- `GET /` — Decoupled dark-mode HTML UI (`app/templates/index.html`)
- `GET /api/stats` — Open/resolved/total counts
- `GET /api/bugs`, `GET /api/bugs/{bug_id}`, `POST /api/bugs`, `PATCH /api/bugs/{bug_id}`, `DELETE /api/bugs/{bug_id}` — Paginated CRUD & search/filter API
- `POST /api/bugs/bulk` — Batch resolve, reopen, or delete bug IDs
- `POST /api/import/junit` — XXE-hardened JUnit XML failure importer
- `GET /api/bugs/export.{csv,md,sarif,json}` — Formula-neutralized CSV (optional `?bom=true`), escaped Markdown, SARIF 2.1.0, and summary JSON exports

---

## Setup & Running Tests

### 1. Create a Virtual Environment & Install Dependencies
Always activate one `.venv` before installing dependencies and running `pytest` so the same Python interpreter executes both API and Chromium tests:

```powershell
# Windows (PowerShell)
py -3.12 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
python -m playwright install chromium
```

```bash
# Linux / macOS
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
python -m playwright install --with-deps chromium
```

You can also build/install cleanly via `pip install .` (`pyproject.toml` packages `app/templates/index.html` inside the wheel).

### 2. Run Full Suite (JUnit XML + Standalone HTML Report)
```bash
python -m pytest -v --junitxml=reports/junit.xml
```
If running **unit/API tests only** in an environment without Playwright installed, filter out `@pytest.mark.e2e` explicitly (`python -m pytest -v -m "not e2e"`). By default, `tests/test_ui_playwright.py` fails loudly when Playwright is unavailable rather than passing silently. Set `QA_REPORT_PATH=none` to disable automatic `reports/report.html` writes when desired.

After execution, inspect the generated reports (ignored by `.gitignore`):
- `reports/junit.xml` — CI-compatible JUnit XML test results
- `reports/report.html` — Standalone dark-mode HTML summary report

### 3. Run API or Playwright Tests Individually
```bash
python -m pytest -v -m "not e2e" tests/test_api.py
python -m pytest -v tests/test_ui_playwright.py
```

### 4. Run Local Server for Manual Exploration
```bash
python -m uvicorn app.server:create_app --factory --host 127.0.0.1 --port 8000
```
Then open `http://127.0.0.1:8000` in your browser (or `http://127.0.0.1:8000/docs` for Swagger UI).

## What Was Fixed (Audit Remediation)

- **Explicit Playwright E2E Gate & `.venv` Setup**: Replaced silent `pytest.importorskip("playwright.sync_api")` exit-`0` pass with loud failure unless `-m "not e2e"` (or `QA_ALLOW_SKIP_E2E=1`) is requested, standardized `.venv` + `python -m` instructions in `README.md`, and added `QA_REPORT_PATH` / `--collect-only` guards in `tests/conftest.py`.
- **Redaction-Before-Limit & Idempotent Titles**: Redacted secrets/public IPs *before* enforcing the `120`-char bug title limit cleanly (preserving round-trip `PATCH` on redacted titles) and removed destructive `html.unescape()` mutations on `POST`/`PATCH` titles.
- **UI Pagination, Debounce & Error Visibility**: Added Prev/Next pagination (`limit=50`) in `app/templates/index.html`, debounced `#bug-search` (`180ms`), abort-checked `/api/bugs` & `/api/stats` races, and surfaced `/api/stats` HTTP/network errors in `#error-banner`.
- **Security, Packaging & Clean Tests**: Rejected HTTP/1.0 empty `Host` headers on loopback (`403`), closed SQLite handles cleanly on `PRAGMA` failures + redacted `db_path` errors, added `db_path` default to `create_app()`, packaged `app/templates/index.html` via `pyproject.toml`, and renamed all `test_cycle*` tests to descriptive behavioral names.

---

## Continuous Integration

Every push or pull request targeting `main` runs [`.github/workflows/ci.yml`](.github/workflows/ci.yml), which tests Python `3.9`, `3.11`, and `3.12`, installs `requirements.txt` and builds/verifies the non-editable package wheel, installs Playwright Chromium with system dependencies, runs `pytest -v --junitxml=reports/junit.xml`, and uploads `reports/` (`junit.xml` + `report.html`) as a workflow artifact.

---

## Author

Maintained by **Abdelrahman Abouzed** — [GitHub `@abdelrahmanabuzed-onepice`](https://github.com/abdelrahmanabuzed-onepice) • [QA Playwright API Starter Overview](https://abdelrahmanabuzed-onepice.github.io/#qa-playwright-api-starter) • [Portfolio Hub](https://abdelrahmanabuzed-onepice.github.io/).

**بالعربية:** بيئة اختبار أتمتة متكاملة لاختبار واجهات برمجة التطبيقات (**FastAPI**) ومتصفح **Playwright Chromium** على سطح المكتب والموبايل مع تصدير تقارير **CSV** و**SARIF** و**Markdown** آمنة.

---

## License

Licensed under the [MIT License](LICENSE).
