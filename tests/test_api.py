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


def test_stats_and_safe_csv_export(app_server: str):
    r1 = httpx.post(
        f"{app_server}/api/bugs",
        json={"title": "=CMD|' /C calc'!A0 formula probe", "severity": "critical"},
        timeout=5.0,
    ).json()
    httpx.post(
        f"{app_server}/api/bugs",
        json={"title": "Normal regression bug", "severity": "low"},
        timeout=5.0,
    )
    httpx.patch(
        f"{app_server}/api/bugs/{r1['id']}",
        json={"status": "resolved"},
        timeout=5.0,
    )

    stats = httpx.get(f"{app_server}/api/stats", timeout=5.0).json()
    assert stats["total"] == 2
    assert stats["open"] == 1
    assert stats["resolved"] == 1
    assert stats["by_severity"]["critical"] == 1
    assert stats["by_severity"]["low"] == 1

    csv_resp = httpx.get(f"{app_server}/api/bugs/export.csv", timeout=5.0)
    assert csv_resp.status_code == 200
    assert "text/csv" in csv_resp.headers.get("content-type", "")
    assert "attachment;" in csv_resp.headers.get("content-disposition", "")
    assert "'=CMD" in csv_resp.text
    assert "Normal regression bug" in csv_resp.text


def test_security_headers_sarif_export_ip_redaction_and_bug_edit(app_server: str):
    created = httpx.post(
        f"{app_server}/api/bugs",
        json={"title": "Leak on 203.0.113.55 vs 127.0.0.1", "severity": "high"},
        timeout=5.0,
    ).json()
    httpx.post(
        f"{app_server}/api/bugs",
        json={"title": "Minor cosmetic spacing", "severity": "low"},
        timeout=5.0,
    )

    edited = httpx.patch(
        f"{app_server}/api/bugs/{created['id']}",
        json={"title": "Auth leak on 203.0.113.55 vs 127.0.0.1", "severity": "critical"},
        timeout=5.0,
    )
    assert edited.status_code == 200
    assert edited.json()["severity"] == "critical"
    assert edited.headers.get("x-content-type-options") == "nosniff"
    assert edited.headers.get("x-frame-options") == "DENY"
    assert edited.headers.get("referrer-policy") == "no-referrer"

    empty_patch = httpx.patch(f"{app_server}/api/bugs/{created['id']}", json={}, timeout=5.0)
    assert empty_patch.status_code == 422

    sarif_resp = httpx.get(
        f"{app_server}/api/bugs/export.sarif",
        params={"severity": "critical"},
        timeout=5.0,
    )
    assert sarif_resp.status_code == 200
    sarif = sarif_resp.json()
    assert sarif["version"] == "2.1.0"
    assert len(sarif["runs"][0]["results"]) == 1
    msg = sarif["runs"][0]["results"][0]["message"]["text"]
    assert "203.0.113.55" not in msg
    assert "[REDACTED-IP]" in msg
    assert "127.0.0.1" in msg


def test_secret_redaction_markdown_export_csv_bom_and_bulk_triage(app_server: str):
    b1 = httpx.post(
        f"{app_server}/api/bugs",
        json={"title": "Bearer gsk_1234567890abcdef1234 at https://u:pw@203.0.113.99 | pipe", "severity": "critical"},
        timeout=5.0,
    ).json()
    b2 = httpx.post(
        f"{app_server}/api/bugs",
        json={"title": "Arabic UI bug تقرير واجهة عربي", "severity": "medium"},
        timeout=5.0,
    ).json()

    md_resp = httpx.get(f"{app_server}/api/bugs/export.md", timeout=5.0)
    assert md_resp.status_code == 200
    assert md_resp.headers.get("permissions-policy") is not None
    assert "gsk_1234567890abcdef1234" not in md_resp.text
    assert "u:pw" not in md_resp.text
    assert "203.0.113.99" not in md_resp.text
    assert "[REDACTED-SECRET]" in md_resp.text
    assert "[REDACTED-IP]" in md_resp.text
    assert "\\| pipe" in md_resp.text

    bom_csv = httpx.get(f"{app_server}/api/bugs/export.csv", params={"bom": "true"}, timeout=5.0)
    assert bom_csv.status_code == 200
    assert bom_csv.content.startswith(b"\xef\xbb\xbf")

    bulk_res = httpx.post(
        f"{app_server}/api/bugs/bulk",
        json={"action": "resolve", "ids": [b1["id"], b2["id"]]},
        timeout=5.0,
    )
    assert bulk_res.status_code == 200
    assert bulk_res.json() == {"action": "resolve", "affected": 2}
    assert httpx.get(f"{app_server}/api/stats", timeout=5.0).json()["resolved"] == 2

    bulk_del = httpx.post(
        f"{app_server}/api/bugs/bulk",
        json={"action": "delete", "ids": [b1["id"]]},
        timeout=5.0,
    )
    assert bulk_del.status_code == 200
    assert bulk_del.json() == {"action": "delete", "affected": 1}


def test_csp_ipv6_win_user_paths_and_spaced_csv_formula_guard(app_server: str):
    home = httpx.get(f"{app_server}/", timeout=5.0)
    assert home.status_code == 200
    assert "frame-ancestors 'none'" in home.headers.get("content-security-policy", "")

    b_tok = httpx.post(
        f"{app_server}/api/bugs",
        json={"title": "  =CMD() github_pat_1234567890abcdef1234 xoxb-1234567890-abcdef", "severity": "high"},
        timeout=5.0,
    ).json()
    b_net = httpx.post(
        f"{app_server}/api/bugs",
        json={"title": r"C:\Users\nuns\s.txt C:\Users\Public\ok.txt [2001:db8::1] ::1 10:12:45", "severity": "low"},
        timeout=5.0,
    ).json()

    md_text = httpx.get(f"{app_server}/api/bugs/export.md", timeout=5.0).text
    assert "github_pat_1234567890abcdef1234" not in md_text
    assert "xoxb-1234567890-abcdef" not in md_text
    assert r"C:\Users\[REDACTED-USER]\s.txt" in md_text
    assert r"C:\Users\Public\ok.txt" in md_text
    assert "2001:db8::1" not in md_text
    assert "[REDACTED-IP]" in md_text
    assert "::1" in md_text
    assert "10:12:45" in md_text

    csv_text = httpx.get(f"{app_server}/api/bugs/export.csv", timeout=5.0).text
    assert "'=CMD()" in csv_text
    assert b_tok["id"] > 0 and b_net["id"] > b_tok["id"]

    from app import server as qa_server
    assert qa_server._safe_csv_cell("  =CMD()") == "'  =CMD()"
    assert qa_server._safe_csv_cell("line1\r\nline2") == "line1\nline2"


def test_junit_xml_import_xxe_guard_and_forward_slash_kv_redaction(app_server: str):
    from app import server as qa_server

    # 1. Forward-slash Windows paths + Token/KV secrets idempotent redaction
    raw = "cfg=C:/Users/abdelrahman/secret.txt pub=C:/Users/Public/ok.txt Authorization: Token tok999 x-api-key=secretKey77"
    once = qa_server._redact_public_ips(raw)
    twice = qa_server._redact_public_ips(once)
    assert once == twice
    assert "C:/Users/[REDACTED-USER]/secret.txt" in once
    assert "C:/Users/Public/ok.txt" in once
    assert "abdelrahman" not in once
    assert "tok999" not in once
    assert "secretKey77" not in once

    # 2. XXE / DOCTYPE rejected cleanly (HTTP 400)
    xxe_payload = '<?xml version="1.0"?><!DOCTYPE foo [<!ENTITY xxe SYSTEM "file:///etc/passwd">]><testsuite><testcase name="t"><failure message="&xxe;"/></testcase></testsuite>'
    xxe_res = httpx.post(f"{app_server}/api/import/junit", json={"xml": xxe_payload}, timeout=5.0)
    assert xxe_res.status_code == 400
    assert "XXE" in xxe_res.json()["detail"]

    # 3. Valid JUnit XML imports failures/errors with IP redaction & deduplicates open duplicates
    junit_xml = """<?xml version="1.0" encoding="utf-8"?>
    <testsuite name="pytest" tests="3" failures="1" errors="1">
      <testcase classname="tests.test_net" name="test_pass" time="0.01"/>
      <testcase classname="tests.test_net" name="test_timeout" time="1.0">
        <error message="Connection reset from 198.51.100.77"/>
      </testcase>
      <testcase classname="tests.test_ui" name="test_layout" time="0.2">
        <failure message="AssertionError: expected ok"/>
      </testcase>
    </testsuite>"""
    imp1 = httpx.post(f"{app_server}/api/import/junit", json={"xml": junit_xml}, timeout=5.0)
    assert imp1.status_code == 200
    d1 = imp1.json()
    assert d1["imported"] == 2
    assert d1["skipped_duplicates"] == 0
    titles = [b["title"] for b in d1["bugs"]]
    assert any("198.51.100.77" not in t and "[REDACTED-IP]" in t for t in titles)
    assert d1["bugs"][0]["severity"] == "high"
    assert d1["bugs"][1]["severity"] == "medium"

    # Second import skips identical open failures cleanly
    imp2 = httpx.post(f"{app_server}/api/import/junit", json={"xml": junit_xml}, timeout=5.0)
    assert imp2.status_code == 200
    assert imp2.json()["imported"] == 0
    assert imp2.json()["skipped_duplicates"] == 2

    # UI template renders export controls & stats pill
    home_html = httpx.get(f"{app_server}/", timeout=5.0).text
    assert "/api/bugs/export.sarif" in home_html
    assert "/api/bugs/export.json" in home_html
    assert 'id="stats-summary"' in home_html


def test_json_export_proxy_auth_quoted_kv_and_prose_preservation(app_server: str):
    from app import server as qa_server

    raw = (
        "Proxy-Authorization: Basic dXNlcjpwYXNz "
        "X-Api-Key: hdr_sec_88 "
        "password=\"qSec!\" client_secret='cSec' "
        "github_pat_1234567890ab Basic docs stay readable"
    )
    once = qa_server._redact_public_ips(raw)
    assert qa_server._redact_public_ips(once) == once
    assert "dXNlcjpwYXNz" not in once
    assert "hdr_sec_88" not in once
    assert "qSec!" not in once
    assert "cSec" not in once
    assert "github_pat_1234567890ab" not in once
    assert "Basic docs stay readable" in once

    b1 = httpx.post(
        f"{app_server}/api/bugs",
        json={"title": "Leak Proxy-Authorization: Basic secret123 on 198.51.100.77 vs 127.0.0.1", "severity": "critical"},
        timeout=5.0,
    ).json()
    httpx.post(
        f"{app_server}/api/bugs",
        json={"title": "Minor label spacing", "severity": "low"},
        timeout=5.0,
    )
    httpx.patch(f"{app_server}/api/bugs/{b1['id']}", json={"status": "resolved"}, timeout=5.0)

    exp = httpx.get(f"{app_server}/api/bugs/export.json", params={"status": "resolved"}, timeout=5.0)
    assert exp.status_code == 200
    assert 'filename="qa_bugs.json"' in exp.headers.get("content-disposition", "")
    data = exp.json()
    assert data["summary"] == {
        "total": 1,
        "open": 0,
        "resolved": 1,
        "by_severity": {"low": 0, "medium": 0, "high": 0, "critical": 1},
    }
    title_out = data["bugs"][0]["title"]
    assert "secret123" not in title_out
    assert "198.51.100.77" not in title_out
    assert "[REDACTED-IP]" in title_out
    assert "127.0.0.1" in title_out


def test_corp_headers_xxe_dtd_prose_json_secrets_and_linux_home_redaction(app_server: str):
    from app import server as qa_server

    raw = (
        "Token bucket ok; Basic docs ready; bind=0.0.0.0:8080; home=/home/abdelrahman/bin; "
        "--password=\"qSec!\" {\"client_secret\": \"sec_12345\", \"Proxy-Authorization\": \"Basic dXNlcjpwYXNz\"} "
        "x-goog-api-key: raw_goog_1 Authorization: raw_hdr_2 "
        "ci=ghs_serviceToken1234 pat=github_pat_1234567890abcd hf=hf_abcdef123456"
    )
    once = qa_server._redact_public_ips(raw)
    assert qa_server._redact_public_ips(once) == once
    assert "Token bucket ok" in once
    assert "Basic docs ready" in once
    assert "bind=0.0.0.0:8080" in once
    assert "/home/[REDACTED-USER]/bin" in once
    assert "abdelrahman" not in once
    assert "--password=\"[REDACTED-SECRET]\"" in once
    assert "\"client_secret\": \"[REDACTED-SECRET]\"" in once
    assert "\"Proxy-Authorization\": \"Basic [REDACTED-SECRET]\"" in once
    for leaked in ("qSec!", "sec_12345", "dXNlcjpwYXNz", "raw_goog_1", "raw_hdr_2", "ghs_serviceToken1234", "github_pat_1234567890abcd", "hf_abcdef123456"):
        assert leaked not in once

    health = httpx.get(f"{app_server}/health", timeout=5.0)
    assert health.status_code == 200
    assert health.headers.get("cross-origin-resource-policy") == "same-origin"
    assert health.headers.get("x-permitted-cross-domain-policies") == "none"

    dtd_res = httpx.post(
        f"{app_server}/api/import/junit",
        json={"xml": '<?xml version="1.0"?><!ELEMENT foo ANY><testsuite/>'},
        timeout=5.0,
    )
    assert dtd_res.status_code == 400
    assert "XXE" in dtd_res.json()["detail"]


def test_get_bug_by_id_bounds_junit_blank_msg_csv_nbsp_markdown_backtick_and_redaction(app_server: str):
    import pytest
    from app import server as qa_server

    # 1. GET /api/bugs/{id} + positive bug_id validation (<=0 returns 422) + 404 on missing positive id
    created = httpx.post(
        f"{app_server}/api/bugs",
        json={"title": "Single fetch check via `code` | col at 203.0.113.44", "severity": "high"},
        timeout=5.0,
    )
    assert created.status_code == 201
    bug_id = created.json()["id"]

    fetched = httpx.get(f"{app_server}/api/bugs/{bug_id}", timeout=5.0)
    assert fetched.status_code == 200
    assert fetched.json()["id"] == bug_id
    assert "203.0.113.44" not in fetched.json()["title"]
    assert "[REDACTED-IP]" in fetched.json()["title"]

    assert httpx.get(f"{app_server}/api/bugs/999999", timeout=5.0).status_code == 404
    assert httpx.get(f"{app_server}/api/bugs/0", timeout=5.0).status_code == 422
    assert httpx.patch(f"{app_server}/api/bugs/0", json={"status": "resolved"}, timeout=5.0).status_code == 422
    assert httpx.delete(f"{app_server}/api/bugs/-1", timeout=5.0).status_code == 422

    # 2. Reject NUL byte and whitespace/nbsp-only titles with HTTP 422
    assert httpx.post(f"{app_server}/api/bugs", json={"title": "bad\x00title"}, timeout=5.0).status_code == 422
    assert httpx.post(f"{app_server}/api/bugs", json={"title": "&nbsp; &#32;"}, timeout=5.0).status_code == 422

    # 3. Markdown escapes backticks & pipes uniformly via _md_cell, CSV blocks NBSP/vertical-tab formulas
    md_text = httpx.get(f"{app_server}/api/bugs/export.md", timeout=5.0).text
    assert "\\`code\\`" in md_text
    assert "\\| col" in md_text
    assert qa_server._safe_csv_cell("\u00a0=1+1") == "'\u00a0=1+1"
    assert qa_server._safe_csv_cell("\x0b=CMD()") == "'\x0b=CMD()"

    # 4. Secret & path redaction upgrades: whitespace --flag, secret-key, 12+ sk-/AQ./SG., ';' delimiter
    raw_secret = (
        "--api-key cliSecret99 secret-key=kvSec77 "
        "sk-live-Abcdef123456 AQ.Abcdef123456 SG.Abcdef123456 "
        r"win=C:\Users\Abdelrahman;ok nix=/home/abdelrahman;ok "
        "Token bucket prose stays clear"
    )
    redacted = qa_server._redact_public_ips(raw_secret)
    assert qa_server._redact_public_ips(redacted) == redacted
    for leaked in ("cliSecret99", "kvSec77", "sk-live-Abcdef123456", "AQ.Abcdef123456", "SG.Abcdef123456", "Abdelrahman", "abdelrahman"):
        assert leaked not in redacted
    assert "--api-key [REDACTED-SECRET]" in redacted
    assert r"C:\Users\[REDACTED-USER];ok" in redacted
    assert "/home/[REDACTED-USER];ok" in redacted
    assert "Token bucket prose stays clear" in redacted

    # 5. JUnit parser falls back to body text when message="   " and rejects NUL bytes
    with pytest.raises(ValueError, match="NUL"):
        qa_server.parse_junit_failures("<testsuite>\x00</testsuite>")
    parsed = qa_server.parse_junit_failures(
        '<testsuite><testcase name="t_blank"><failure message="   ">AssertionError: fallback detail\nmore</failure></testcase></testsuite>'
    )
    assert len(parsed) == 1
    assert "AssertionError: fallback detail" in parsed[0]["title"]






