# QA Playwright & API Automation Starter

[![Python 3.11](https://img.shields.io/badge/Python-3.11-blue.svg?logo=python&logoColor=white)](https://www.python.org/)
[![FastAPI](https://img.shields.io/badge/FastAPI-0.115%2B-009688.svg?logo=fastapi&logoColor=white)](https://fastapi.tiangolo.com/)
[![Playwright](https://img.shields.io/badge/Playwright-Chromium_E2E-2EAD33.svg?logo=playwright&logoColor=white)](https://playwright.dev/python/)
[![CI](https://img.shields.io/badge/CI-GitHub_Actions-2088FF.svg?logo=githubactions&logoColor=white)](.github/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/License-MIT-green.svg)](LICENSE)

A self-contained, portfolio-ready **QA Automation & API Testing** starter project combining:
- A lightweight **FastAPI + SQLite (WAL)** bug & triage tracker (`app/server.py`) with pagination, search/status/severity filtering, Pydantic validation, and responsive dark-mode UI
- **REST API integration tests** via `httpx` (`tests/test_api.py`) covering CRUD, pagination/filtering, 422 validation edge cases, and 404 handling
- **Headless Chromium E2E UI tests** via `Playwright` (`tests/test_ui_playwright.py`) covering desktop & mobile (`390x844`) viewports, persistence across reload, live search + status filtering, and error banner validation
- Automated **pytest** execution producing both **JUnit XML** (`reports/junit.xml`) and a standalone **HTML test report** (`reports/report.html`)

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
│   └── server.py                 # FastAPI REST API + SQLite WAL persistence + responsive HTML UI
├── tests/
│   ├── conftest.py               # Ephemeral localhost uvicorn fixture + standalone HTML report hook
│   ├── test_api.py               # REST API CRUD, pagination, filtering, 422/404 edge cases
│   └── test_ui_playwright.py     # Chromium E2E tests (desktop + 390x844 mobile viewport)
├── LICENSE                       # MIT License
├── pytest.ini
├── requirements.txt
├── README.md
└── .gitignore
```

---

## Setup & Running Tests

### 1. Install Dependencies & Playwright Browser
```bash
pip install -r requirements.txt
playwright install chromium
```
*On Linux/CI runners, install Chromium OS dependencies as well:*
```bash
playwright install --with-deps chromium
```

### 2. Run Full Suite (JUnit XML + Standalone HTML Report)
On Windows (Python 3.11):
```bash
py -3.11 -m pytest -v --junitxml=reports/junit.xml
```
On Linux / macOS:
```bash
pytest -v --junitxml=reports/junit.xml
```
After execution, inspect the generated reports (ignored by `.gitignore`):
- `reports/junit.xml` — CI-compatible JUnit XML test results
- `reports/report.html` — Standalone dark-mode HTML summary report

### 3. Run API or Playwright Tests Individually
```bash
py -3.11 -m pytest -v tests/test_api.py
py -3.11 -m pytest -v tests/test_ui_playwright.py
```

### 4. Run Local Server for Manual Exploration
```bash
py -3.11 -c "import uvicorn; from pathlib import Path; from app.server import create_app; uvicorn.run(create_app(Path('local_bugs.sqlite')), host='127.0.0.1', port=8000)"
```
Then open `http://127.0.0.1:8000` in your browser (or `http://127.0.0.1:8000/docs` for Swagger UI).

---

## Continuous Integration

Every push or pull request targeting `main` runs [`.github/workflows/ci.yml`](.github/workflows/ci.yml), which sets up Python 3.11, installs `requirements.txt`, installs Playwright Chromium with system dependencies, runs `pytest -v --junitxml=reports/junit.xml`, and uploads `reports/` (`junit.xml` + `report.html`) as a workflow artifact.

---

## Author

Maintained by **Abdelrahman Abouzed** — [GitHub `@abdelrahmanabuzed-onepice`](https://github.com/abdelrahmanabuzed-onepice) • [QA Playwright API Starter Overview](https://abdelrahmanabuzed-onepice.github.io/#qa-playwright-api-starter) • [Portfolio Hub](https://abdelrahmanabuzed-onepice.github.io/).

**بالعربية:** بيئة اختبار أتمتة متكاملة لاختبار واجهات برمجة التطبيقات (**FastAPI**) ومتصفح **Playwright Chromium** على سطح المكتب والموبايل مع تصدير تقارير **CSV** و**SARIF** و**Markdown** آمنة.

---

## License

Licensed under the [MIT License](LICENSE).
