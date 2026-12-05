"""REST API integration tests using httpx against the live local FastAPI server."""

import httpx


def test_health_endpoint(app_server: str):
    res = httpx.get(f"{app_server}/health", timeout=5.0)
    assert res.status_code == 200
    assert res.json() == {"status": "ok"}


def test_create_list_and_filter_bugs(app_server: str):
    # Empty initially
    res = httpx.get(f"{app_server}/api/bugs", timeout=5.0)
    assert res.status_code == 200
    assert res.json() == []

    # Create two bugs
    r1 = httpx.post(
        f"{app_server}/api/bugs",
        json={"title": "  SMTP timeout not retried  ", "severity": "high"},
        timeout=5.0,
    )
    assert r1.status_code == 201
    b1 = r1.json()
    assert b1["title"] == "SMTP timeout not retried"
    assert b1["severity"] == "high"
    assert b1["status"] == "open"

    r2 = httpx.post(
        f"{app_server}/api/bugs",
        json={"title": "Typo in footer", "severity": "low"},
        timeout=5.0,
    )
    assert r2.status_code == 201
    b2 = r2.json()

    # Resolve second bug
    patch_res = httpx.patch(
        f"{app_server}/api/bugs/{b2['id']}",
        json={"status": "resolved"},
        timeout=5.0,
    )
    assert patch_res.status_code == 200
    assert patch_res.json()["status"] == "resolved"

    # Filter by status
    open_bugs = httpx.get(f"{app_server}/api/bugs", params={"status": "open"}, timeout=5.0).json()
    resolved_bugs = httpx.get(f"{app_server}/api/bugs", params={"status": "resolved"}, timeout=5.0).json()
    assert [b["id"] for b in open_bugs] == [b1["id"]]
    assert [b["id"] for b in resolved_bugs] == [b2["id"]]


def test_validation_rejects_blank_title_and_invalid_severity(app_server: str):
    blank = httpx.post(
        f"{app_server}/api/bugs",
        json={"title": "   ", "severity": "medium"},
        timeout=5.0,
    )
    assert blank.status_code == 422

    bad_sev = httpx.post(
        f"{app_server}/api/bugs",
        json={"title": "Valid title", "severity": "urgent"},
        timeout=5.0,
    )
    assert bad_sev.status_code == 422


def test_delete_and_not_found_paths(app_server: str):
    created = httpx.post(
        f"{app_server}/api/bugs",
        json={"title": "Temporary issue", "severity": "critical"},
        timeout=5.0,
    ).json()

    del_res = httpx.delete(f"{app_server}/api/bugs/{created['id']}", timeout=5.0)
    assert del_res.status_code == 200
    assert del_res.json() == {"deleted": created["id"]}

    missing_del = httpx.delete(f"{app_server}/api/bugs/{created['id']}", timeout=5.0)
    assert missing_del.status_code == 404

    missing_patch = httpx.patch(
        f"{app_server}/api/bugs/99999",
        json={"status": "resolved"},
        timeout=5.0,
    )
    assert missing_patch.status_code == 404


def test_pagination_and_multi_filtering(app_server: str):
    items = [
        {"title": "Auth token expiration bug", "severity": "high"},
        {"title": "Auth cookie missing HttpOnly", "severity": "critical"},
        {"title": "Dashboard CSS alignment glitch", "severity": "low"},
        {"title": "API pagination offset off-by-one", "severity": "medium"},
        {"title": "Auth rate-limit bypass", "severity": "critical"},
    ]
    created_ids = []
    for item in items:
        r = httpx.post(f"{app_server}/api/bugs", json=item, timeout=5.0)
        assert r.status_code == 201
        created_ids.append(r.json()["id"])

    # Resolve the second item ("Auth cookie missing HttpOnly")
    r_patch = httpx.patch(
        f"{app_server}/api/bugs/{created_ids[1]}",
        json={"status": "resolved"},
        timeout=5.0,
    )
    assert r_patch.status_code == 200

    # Pagination: limit=2, offset=1 -> items[1], items[2]
    page = httpx.get(
        f"{app_server}/api/bugs", params={"limit": 2, "offset": 1}, timeout=5.0
    ).json()
    assert [b["id"] for b in page] == created_ids[1:3]

    # Severity filter
    crit = httpx.get(
        f"{app_server}/api/bugs", params={"severity": "critical"}, timeout=5.0
    ).json()
    assert [b["id"] for b in crit] == [created_ids[1], created_ids[4]]

    # Search q + status combined filter (case-insensitive)
    open_auth = httpx.get(
        f"{app_server}/api/bugs", params={"status": "open", "q": "AUTH"}, timeout=5.0
    ).json()
    assert [b["id"] for b in open_auth] == [created_ids[0], created_ids[4]]


def test_invalid_payloads_and_query_params(app_server: str):
    # Missing required title
    assert httpx.post(f"{app_server}/api/bugs", json={"severity": "low"}, timeout=5.0).status_code == 422

    # Over-length title (>120 chars)
    assert (
        httpx.post(
            f"{app_server}/api/bugs",
            json={"title": "x" * 121, "severity": "low"},
            timeout=5.0,
        ).status_code
        == 422
    )

    # Malformed JSON body
    bad_json = httpx.post(
        f"{app_server}/api/bugs",
        content=b"{not-json",
        headers={"Content-Type": "application/json"},
        timeout=5.0,
    )
    assert bad_json.status_code == 422

    # Invalid PATCH status
    created = httpx.post(
        f"{app_server}/api/bugs", json={"title": "Patch edge", "severity": "low"}, timeout=5.0
    ).json()
    assert (
        httpx.patch(
            f"{app_server}/api/bugs/{created['id']}",
            json={"status": "archived"},
            timeout=5.0,
        ).status_code
        == 422
    )

    # Invalid query params on GET /api/bugs
    assert httpx.get(f"{app_server}/api/bugs", params={"status": "closed"}, timeout=5.0).status_code == 422
    assert httpx.get(f"{app_server}/api/bugs", params={"severity": "blocker"}, timeout=5.0).status_code == 422
    assert httpx.get(f"{app_server}/api/bugs", params={"limit": 0}, timeout=5.0).status_code == 422
    assert httpx.get(f"{app_server}/api/bugs", params={"limit": 501}, timeout=5.0).status_code == 422
    assert httpx.get(f"{app_server}/api/bugs", params={"offset": -1}, timeout=5.0).status_code == 422
    assert httpx.patch(f"{app_server}/api/bugs/abc", json={"status": "resolved"}, timeout=5.0).status_code == 422


def test_reopen_resolved_bug_and_special_characters(app_server: str):
    created = httpx.post(
        f"{app_server}/api/bugs",
        json={"title": "XSS &amp; payload <script>alert(1)</script>", "severity": "high"},
        timeout=5.0,
    ).json()
    assert created["title"] == "XSS & payload <script>alert(1)</script>"

    resolved = httpx.patch(
        f"{app_server}/api/bugs/{created['id']}", json={"status": "resolved"}, timeout=5.0
    ).json()
    assert resolved["status"] == "resolved"

    reopened = httpx.patch(
        f"{app_server}/api/bugs/{created['id']}", json={"status": "open"}, timeout=5.0
    ).json()
    assert reopened["status"] == "open"


def test_search_escapes_sql_like_wildcards(app_server: str):
    b_pct = httpx.post(
        f"{app_server}/api/bugs",
        json={"title": "100% CPU spike in worker", "severity": "high"},
        timeout=5.0,
    ).json()
    httpx.post(
        f"{app_server}/api/bugs",
        json={"title": "Normal UI alignment issue", "severity": "low"},
        timeout=5.0,
    )

    pct_matches = httpx.get(
        f"{app_server}/api/bugs", params={"q": "%"}, timeout=5.0
    ).json()
    assert [b["id"] for b in pct_matches] == [b_pct["id"]]

    underscore_matches = httpx.get(
        f"{app_server}/api/bugs", params={"q": "_"}, timeout=5.0
    ).json()
    assert underscore_matches == []

