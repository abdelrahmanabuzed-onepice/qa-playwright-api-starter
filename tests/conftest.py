"""Shared pytest fixtures: ephemeral localhost FastAPI server + standalone HTML report hook."""

import html
import os
import socket
import threading
import time
from datetime import datetime, timezone
from pathlib import Path

import httpx
import pytest
import uvicorn

from app.server import _redact_public_ips, atomic_write_text, create_app


_TEST_RESULTS: list[dict] = []
_SESSION_START: float = 0.0


def pytest_sessionstart(session):
    global _SESSION_START
    _TEST_RESULTS.clear()
    _SESSION_START = time.monotonic()


@pytest.hookimpl(hookwrapper=True)
def pytest_runtest_makereport(item, call):
    outcome = yield
    report = outcome.get_result()
    if (
        report.when == "call"
        or (report.when in ("setup", "teardown") and report.failed)
        or (report.when == "setup" and report.skipped)
    ):
        _TEST_RESULTS.append(
            {
                "nodeid": report.nodeid,
                "outcome": report.outcome.upper(),
                "duration": report.duration,
                "detail": str(report.longrepr) if report.failed else "",
            }
        )


def pytest_sessionfinish(session, exitstatus):
    raw_report_env = (os.environ.get("QA_REPORT_PATH") or "").strip()
    if raw_report_env.lower() == "none":
        return
    if session is not None and getattr(getattr(session, "config", None), "option", None) is not None:
        if getattr(session.config.option, "collectonly", False):
            return
    report_path = (
        Path(raw_report_env)
        if raw_report_env
        else Path(__file__).resolve().parent.parent / "reports" / "report.html"
    )
    report_path.parent.mkdir(parents=True, exist_ok=True)

    total = len(_TEST_RESULTS)
    passed = sum(1 for r in _TEST_RESULTS if r["outcome"] == "PASSED")
    failed = sum(1 for r in _TEST_RESULTS if r["outcome"] == "FAILED")
    skipped = sum(1 for r in _TEST_RESULTS if r["outcome"] == "SKIPPED")
    elapsed = max(0.0, time.monotonic() - _SESSION_START)
    generated = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")

    rows_html = []
    for r in _TEST_RESULTS:
        badge_cls = r["outcome"].lower()
        safe_detail = _redact_public_ips(str(r["detail"])) if r["detail"] else ""
        detail_html = (
            f"<pre>{html.escape(safe_detail)}</pre>" if safe_detail else "<span class='muted'>—</span>"
        )
        safe_nodeid = _redact_public_ips(str(r["nodeid"]))
        rows_html.append(
            "<tr>"
            f"<td><code>{html.escape(safe_nodeid)}</code></td>"
            f"<td><span class='badge {badge_cls}'>{html.escape(r['outcome'])}</span></td>"
            f"<td>{r['duration']:.3f}s</td>"
            f"<td>{detail_html}</td>"
            "</tr>"
        )

    doc = f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>QA Playwright &amp; API Test Report</title>
  <style>
    *, *::before, *::after {{ box-sizing: border-box; }}
    body {{ font-family: 'Segoe UI', sans-serif; background: #0f172a; color: #e2e8f0; margin: 0; padding: 24px; }}
    .wrap {{ max-width: 1040px; margin: 0 auto; background: #1e293b; border: 1px solid #334155; border-radius: 14px; padding: 24px; }}
    h1 {{ margin: 0 0 6px; font-size: 22px; color: #f8fafc; }}
    .meta {{ color: #94a3b8; font-size: 13px; margin-bottom: 18px; }}
    .stats {{ display: grid; grid-template-columns: repeat(4, 1fr); gap: 12px; margin-bottom: 20px; }}
    .card {{ background: #0f172a; border: 1px solid #334155; border-radius: 10px; padding: 14px; text-align: center; }}
    .num {{ font-size: 26px; font-weight: 700; }}
    .lbl {{ font-size: 12px; color: #94a3b8; text-transform: uppercase; margin-top: 4px; }}
    table {{ width: 100%; border-collapse: collapse; font-size: 14px; }}
    th, td {{ text-align: left; padding: 10px 12px; border-bottom: 1px solid #334155; vertical-align: top; }}
    th {{ color: #94a3b8; font-size: 12px; text-transform: uppercase; }}
    code {{ font-family: Consolas, monospace; font-size: 13px; color: #93c5fd; }}
    .badge {{ display: inline-block; padding: 2px 8px; border-radius: 6px; font-size: 12px; font-weight: 700; }}
    .badge.passed {{ background: rgba(16, 185, 129, 0.2); color: #34d399; }}
    .badge.failed {{ background: rgba(239, 68, 68, 0.2); color: #f87171; }}
    .badge.skipped {{ background: rgba(251, 191, 36, 0.2); color: #fbbf24; }}
    .muted {{ color: #64748b; }}
    pre {{ margin: 0; white-space: pre-wrap; color: #fca5a5; font-size: 12px; }}
    @media (max-width: 640px) {{ .stats {{ grid-template-columns: repeat(2, 1fr); }} }}
  </style>
</head>
<body>
  <div class="wrap">
    <h1>QA Playwright &amp; API Test Report</h1>
    <div class="meta">Generated: {html.escape(generated)} &middot; Duration: {elapsed:.2f}s &middot; Exit status: {exitstatus}</div>
    <div class="stats">
      <div class="card"><div class="num">{total}</div><div class="lbl">Total</div></div>
      <div class="card"><div class="num" style="color:#34d399">{passed}</div><div class="lbl">Passed</div></div>
      <div class="card"><div class="num" style="color:#f87171">{failed}</div><div class="lbl">Failed</div></div>
      <div class="card"><div class="num" style="color:#fbbf24">{skipped}</div><div class="lbl">Skipped</div></div>
    </div>
    <table>
      <thead><tr><th>Test</th><th>Status</th><th>Duration</th><th>Details</th></tr></thead>
      <tbody>{''.join(rows_html)}</tbody>
    </table>
  </div>
</body>
</html>
"""
    atomic_write_text(report_path, doc, encoding="utf-8")


def _find_free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


@pytest.fixture()
def app_server(tmp_path: Path):
    """Launch isolated FastAPI server backed by a temporary SQLite DB."""
    db_file = tmp_path / "qa_test.sqlite"
    app = create_app(db_file)
    port = _find_free_port()
    config = uvicorn.Config(app, host="127.0.0.1", port=port, log_level="error", ws="none")
    server = uvicorn.Server(config)

    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()

    base_url = f"http://127.0.0.1:{port}"
    deadline = time.monotonic() + 8.0
    while time.monotonic() < deadline:
        try:
            r = httpx.get(f"{base_url}/health", timeout=0.5)
            if r.status_code == 200:
                break
        except httpx.HTTPError:
            time.sleep(0.05)
    else:
        server.should_exit = True
        thread.join(timeout=2.0)
        raise RuntimeError("Test server failed to start within timeout")

    try:
        yield base_url
    finally:
        server.should_exit = True
        thread.join(timeout=3.0)
