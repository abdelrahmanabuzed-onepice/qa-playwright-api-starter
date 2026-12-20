"""End-to-end browser UI tests using Playwright Chromium against the live local app."""

import os
from typing import Optional
import pytest

_PLAYWRIGHT_IMPORT_ERR: Optional[BaseException] = None
try:
    from playwright.sync_api import sync_playwright
except ImportError as exc:  # pragma: no cover - verified on Playwright-less Python
    sync_playwright = None  # type: ignore[assignment]
    _PLAYWRIGHT_IMPORT_ERR = exc

pytestmark = pytest.mark.e2e


@pytest.fixture(scope="module", autouse=True)
def _require_playwright_installed():
    if sync_playwright is None:
        if os.environ.get("QA_ALLOW_SKIP_E2E") == "1":
            pytest.skip(f"Playwright unavailable (QA_ALLOW_SKIP_E2E=1): {_PLAYWRIGHT_IMPORT_ERR}")
        raise RuntimeError(
            "Playwright is required for E2E UI tests. Run `playwright install chromium` "
            "or filter unit/API tests with `-m \"not e2e\"`."
        )


def test_ui_create_persists_across_reload(app_server: str):
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        page = browser.new_page()
        page.goto(app_server, wait_until="networkidle")

        assert "QA Bug Tracker" in page.title()
        assert page.locator("#empty-state").is_visible()

        page.fill("#bug-title", "Playwright form submit check")
        page.select_option("#bug-severity", "high")
        page.click("#add-bug-btn")

        bug_row = page.locator("#bug-list li").first
        bug_row.wait_for(state="visible", timeout=5000)
        assert "Playwright form submit check" in bug_row.inner_text()
        assert "HIGH" in bug_row.inner_text().upper()

        # Reload page and confirm SQLite persistence
        page.reload(wait_until="networkidle")
        assert page.locator("#bug-list li").count() == 1
        assert "Playwright form submit check" in page.locator("#bug-list li").first.inner_text()
        browser.close()


def test_ui_validation_error_on_blank_submission(app_server: str):
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        page = browser.new_page()
        page.goto(app_server, wait_until="networkidle")

        page.fill("#bug-title", "   ")
        page.click("#add-bug-btn")

        banner = page.locator("#error-banner")
        banner.wait_for(state="visible", timeout=3000)
        assert "Bug title is required." in banner.inner_text()
        assert page.locator("#bug-list li").count() == 0
        browser.close()


def test_ui_toggle_filter_and_delete_workflow(app_server: str):
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        page = browser.new_page()
        page.goto(app_server, wait_until="networkidle")

        page.fill("#bug-title", "Login 500 error")
        page.select_option("#bug-severity", "critical")
        page.click("#add-bug-btn")
        page.locator("#bug-list li").first.wait_for(state="visible", timeout=5000)

        # Resolve the bug
        page.click("#bug-list li .toggle-btn")
        page.locator("#bug-list li .badge.resolved").wait_for(state="visible", timeout=5000)

        # Filter by Open -> should be empty
        page.click('.filter-btn[data-filter="open"]')
        page.locator("#empty-state").wait_for(state="visible", timeout=5000)

        # Filter by Resolved -> shows 1 bug
        page.click('.filter-btn[data-filter="resolved"]')
        page.locator("#bug-list li").first.wait_for(state="visible", timeout=5000)
        assert page.locator("#bug-list li").count() == 1

        # Delete bug -> returns to empty state
        page.click("#bug-list li .delete-btn")
        page.locator("#empty-state").wait_for(state="visible", timeout=5000)
        assert page.locator("#bug-list li").count() == 0
        browser.close()


def test_ui_search_filter_and_error_banner_recovery(app_server: str):
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        page = browser.new_page()
        page.goto(app_server, wait_until="networkidle")

        # Create 3 bugs
        for title, sev in [
            ("Payment gateway timeout", "critical"),
            ("Payment receipt typo", "low"),
            ("Sidebar overlap on safari", "medium"),
        ]:
            page.fill("#bug-title", title)
            page.select_option("#bug-severity", sev)
            page.click("#add-bug-btn")
            page.locator(f"#bug-list li:has-text('{title}')").wait_for(state="visible", timeout=5000)

        # Resolve the first bug ("Payment gateway timeout")
        page.locator("#bug-list li:has-text('Payment gateway timeout') .toggle-btn").click()
        page.locator("#bug-list li:has-text('Payment gateway timeout') .badge.resolved").wait_for(
            state="visible", timeout=5000
        )

        # Search for "Payment" under All -> 2 items
        page.fill("#bug-search", "Payment")
        page.wait_for_function("() => document.querySelectorAll('#bug-list li').length === 2")

        # Filter Open + Search "Payment" -> 1 item ("Payment receipt typo")
        page.click('.filter-btn[data-filter="open"]')
        page.wait_for_function("() => document.querySelectorAll('#bug-list li').length === 1")
        assert "Payment receipt typo" in page.locator("#bug-list li").first.inner_text()
        csv_href = page.locator("#export-csv").get_attribute("href") or ""
        md_href = page.locator("#export-md").get_attribute("href") or ""
        assert "status=open" in csv_href and "q=Payment" in csv_href and "bom=true" in csv_href
        assert "status=open" in md_href and "q=Payment" in md_href

        # Live DNS-rebinding Host header check against running server
        import httpx

        evil_resp = httpx.get(f"{app_server}/health", headers={"Host": "evil.example:8000"}, timeout=2.0)
        assert evil_resp.status_code == 403

        # Clear search + switch to All -> 3 items
        page.fill("#bug-search", "")
        page.click('.filter-btn[data-filter="all"]')
        page.wait_for_function("() => document.querySelectorAll('#bug-list li').length === 3")

        # Trigger validation error banner and verify recovery on valid submit
        page.fill("#bug-title", "   ")
        page.click("#add-bug-btn")
        banner = page.locator("#error-banner")
        banner.wait_for(state="visible", timeout=3000)
        assert "Bug title is required." in banner.inner_text()

        page.fill("#bug-title", "Recovered valid bug")
        page.click("#add-bug-btn")
        page.locator("#bug-list li:has-text('Recovered valid bug')").wait_for(state="visible", timeout=5000)
        assert not banner.is_visible()
        browser.close()


def test_ui_mobile_viewport_responsive(app_server: str):
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        context = browser.new_context(viewport={"width": 390, "height": 844})
        page = context.new_page()
        page.goto(app_server, wait_until="networkidle")

        page.fill("#bug-title", "Mobile viewport button alignment check with long descriptive title")
        page.select_option("#bug-severity", "high")
        page.click("#add-bug-btn")

        bug_row = page.locator("#bug-list li").first
        bug_row.wait_for(state="visible", timeout=5000)

        # No horizontal overflow on 390x844 mobile viewport
        overflow = page.evaluate(
            "() => ({ scrollWidth: document.documentElement.scrollWidth, innerWidth: window.innerWidth })"
        )
        assert overflow["scrollWidth"] <= overflow["innerWidth"]

        # Key controls and list item fit within 390px viewport width
        for selector in ("#bug-title", "#add-bug-btn", "#bug-search", "#severity-filter", "#bug-list li"):
            box = page.locator(selector).first.bounding_box()
            assert box is not None
            assert box["x"] >= 0
            assert box["x"] + box["width"] <= 390.5

        context.close()
        browser.close()


def test_ui_severity_filter_export_links_and_error_recovery(app_server: str):
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        page = browser.new_page()
        page.goto(app_server, wait_until="networkidle")

        for title, sev in [
            ("Critical auth crash", "critical"),
            ("High latency timeout", "high"),
        ]:
            page.fill("#bug-title", title)
            page.select_option("#bug-severity", sev)
            page.click("#add-bug-btn")
            page.locator(f"#bug-list li:has-text('{title}')").wait_for(state="visible", timeout=5000)

        # Trigger error banner via blank submission
        page.fill("#bug-title", "   ")
        page.click("#add-bug-btn")
        banner = page.locator("#error-banner")
        banner.wait_for(state="visible", timeout=3000)

        # Selecting severity filter reloads list cleanly, clears stale error banner, and syncs all export links
        page.select_option("#severity-filter", "critical")
        page.wait_for_function("() => document.querySelectorAll('#bug-list li').length === 1")
        assert "Critical auth crash" in page.locator("#bug-list li").first.inner_text()
        assert not banner.is_visible()

        for export_sel in ("#export-csv", "#export-md", "#export-sarif", "#export-json"):
            href = page.locator(export_sel).get_attribute("href") or ""
            assert "severity=critical" in href

        # Reset severity filter back to all
        page.select_option("#severity-filter", "all")
        page.wait_for_function("() => document.querySelectorAll('#bug-list li').length === 2")
        browser.close()


def test_ui_pagination_controls_and_stats_error_visibility(app_server: str):
    import httpx

    for i in range(55):
        res = httpx.post(
            f"{app_server}/api/bugs",
            json={"title": f"Paginated bug {i + 1:02d}", "severity": "medium"},
            timeout=5.0,
        )
        assert res.status_code == 201

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        page = browser.new_page(viewport={"width": 1280, "height": 800})
        page.goto(app_server, wait_until="networkidle")

        page.wait_for_function("() => document.querySelectorAll('#bug-list li').length === 50")
        assert "Page 1" in page.locator("#page-info").inner_text()
        assert page.locator("#prev-page-btn").is_disabled()
        assert not page.locator("#next-page-btn").is_disabled()

        page.click("#next-page-btn")
        page.wait_for_function("() => document.querySelectorAll('#bug-list li').length === 5")
        assert "Page 2" in page.locator("#page-info").inner_text()
        assert not page.locator("#prev-page-btn").is_disabled()
        assert page.locator("#next-page-btn").is_disabled()

        # Simulate /api/stats returning HTTP 500 -> error banner surfaces instead of silent failure
        page.route("**/api/stats", lambda route: route.fulfill(status=500, body="stats failure"))
        page.click("#prev-page-btn")
        page.locator("#error-banner").wait_for(state="visible", timeout=5000)
        assert "Failed to load statistics (HTTP 500)" in page.locator("#error-banner").inner_text()
        browser.close()

