# Changelog

## [1.1.1] - 2026-12-20

### Fixed
- **Playwright E2E Enforcement & `.venv` Setup**: Replaced silent `pytest.importorskip("playwright.sync_api")` pass with explicit `RuntimeError` when Playwright is missing unless `-m "not e2e"` (or `QA_ALLOW_SKIP_E2E=1`) is explicitly selected; standardized `.venv` + `python -m` instructions in `README.md` and added `QA_REPORT_PATH` / `--collect-only` guards in `tests/conftest.py`.
- **Title Validation & Idempotency**: Moved IP/secret redaction before the `120`-character bug title limit check in `BugCreate` / `BugUpdate` (`app/server.py`) with `_safe_truncate_redacted(..., 120)` for redacted expansion, and removed destructive `html.unescape()` mutation on stored titles.
- **UI Pagination, Search Debounce & Error Feedback**: Added `Prev`/`Next` pagination (`limit=50`) controls in `app/templates/index.html`, debounced `#bug-search` (`180ms`), aborted stale `/api/stats` requests alongside `/api/bugs`, and surfaced `/api/stats` failures in `#error-banner`.
- **Security, Packaging & Test Cleanliness**: Rejected empty HTTP/1.0 `Host` headers on loopback (`403`), closed SQLite connections on `PRAGMA` errors and redacted paths in `ValueError`, added default `db_path` in `create_app()`, moved `templates/` into `app/templates/` with `pyproject.toml` `package-data`, renamed all `test_cycle*` test functions to descriptive names, and added desktop/mobile screenshots.
