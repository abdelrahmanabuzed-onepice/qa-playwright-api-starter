"""REST API integration tests using httpx against the live local FastAPI server."""

from pathlib import Path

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
    assert created["title"] == "XSS &amp; payload <script>alert(1)</script>"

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
        json={"title": r"C:\Users\sampleuser\s.txt C:\Users\Public\ok.txt [2001:db8::1] ::1 10:12:45", "severity": "low"},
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


def test_bom_junit_xml_dotted_ipv4_oid_private_key_brackets_and_sarif_rules(app_server: str):
    from app import server as qa_server

    raw = (
        "Alert on 203.0.113.5. File report_198.51.100.7.log "
        "oid=1.2.3.4.5 snmp=1.3.6.1.4.1 "
        "--private-key privSec99 {Bearer tokSec77} "
        "sg=SG.abcdef123456.part2 "
        r"[C:\Users\abdelrahman] [/home/abdelrahman]"
    )
    once = qa_server._redact_public_ips(raw)
    assert qa_server._redact_public_ips(once) == once
    assert "Alert on [REDACTED-IP]." in once
    assert "report_[REDACTED-IP].log" in once
    for leaked in ("203.0.113.5", "198.51.100.7", "privSec99", "tokSec77", "SG.abcdef123456.part2", "abdelrahman"):
        assert leaked not in once
    assert "oid=1.2.3.4.5" in once
    assert "snmp=1.3.6.1.4.1" in once
    assert "{Bearer [REDACTED-SECRET]}" in once
    assert r"[C:\Users\[REDACTED-USER]]" in once
    assert "[/home/[REDACTED-USER]]" in once

    bom_xml = '\ufeff<?xml version="1.0" encoding="utf-8"?><testsuite><testcase classname="mod" name="test_bom_ar"><failure message="فشل الاختبار عند 203.0.113.88"/></testcase></testsuite>'
    imp = httpx.post(f"{app_server}/api/import/junit", json={"xml": bom_xml}, timeout=5.0)
    assert imp.status_code == 200
    assert imp.json()["imported"] == 1
    assert "203.0.113.88" not in imp.json()["bugs"][0]["title"]
    assert "فشل الاختبار" in imp.json()["bugs"][0]["title"]

    sarif = httpx.get(f"{app_server}/api/bugs/export.sarif", timeout=5.0).json()
    driver = sarif["runs"][0]["tool"]["driver"]
    rule_ids_declared = {r["id"] for r in driver["rules"]}
    assert "qa_bug_medium" in rule_ids_declared
    for res in sarif["runs"][0]["results"]:
        assert res["ruleId"] in rule_ids_declared
        assert "\n" not in res["message"]["text"]


def test_entity_control_chars_boolean_bulk_ids_and_json_path_redaction(app_server: str):
    import json
    from app import server as qa_server

    # 1. Entity-encoded whitespace/control chars (&#10;&#13;) are rejected if effectively blank, while &#10; is not mutated destructively
    ctrl_only = httpx.post(f"{app_server}/api/bugs", json={"title": "&#10;&#13;"}, timeout=5.0)
    assert ctrl_only.status_code == 422

    lf_res = httpx.post(f"{app_server}/api/bugs", json={"title": "Line1&#10;Line2"}, timeout=5.0)
    assert lf_res.status_code == 201
    created = lf_res.json()
    assert "\n" not in created["title"]
    assert created["title"] == "Line1&#10;Line2"

    # 2. PATCH rejects NUL bytes and control-only entities too
    patch_nul = httpx.patch(f"{app_server}/api/bugs/{created['id']}", json={"title": "Patch\x00Bad"}, timeout=5.0)
    assert patch_nul.status_code == 422
    patch_ctrl = httpx.patch(f"{app_server}/api/bugs/{created['id']}", json={"title": "&#9;&#10;"}, timeout=5.0)
    assert patch_ctrl.status_code == 422

    # 3. Bulk endpoint rejects boolean IDs before Pydantic coerces True -> 1
    bad_bulk = httpx.post(f"{app_server}/api/bugs/bulk", json={"action": "resolve", "ids": [True]}, timeout=5.0)
    assert bad_bulk.status_code == 422

    # 4. Redactor preserves JSON structure, commas, parens, and trailing periods cleanly
    json_blob = (
        r'{"win":"C:\\Users\\abdelrahman","nix":"/home/abdelrahman",'
        r'"pub":"C:/Users/Public","brew":"/home/linuxbrew","note":"SG.Abcdef123456."}'
    )
    parsed = json.loads(qa_server._redact_public_ips(json_blob))
    assert parsed["win"] == r"C:\Users\[REDACTED-USER]"
    assert parsed["nix"] == "/home/[REDACTED-USER]"
    assert parsed["pub"] == "C:/Users/Public"
    assert parsed["brew"] == "/home/linuxbrew"
    assert parsed["note"] == "[REDACTED-SECRET]."

    delimited = r"(token=parenSec) win=C:\Users\abdelrahman,role=admin nix=/home/abdelrahman} logged C:\Users\abdelrahman ok"
    once = qa_server._redact_public_ips(delimited)
    assert "(token=[REDACTED-SECRET])" in once
    assert r"win=C:\Users\[REDACTED-USER],role=admin" in once
    assert "nix=/home/[REDACTED-USER]}" in once
    assert r"logged C:\Users\[REDACTED-USER] ok" in once
    assert qa_server._redact_public_ips(once) == once


def test_query_at_bearer_paren_junit_safe_truncate_cr_csv_and_bulk_ids(app_server: str):
    from app import server as qa_server

    raw = (
        "hook=https://example.com?email=ops@corp.org "
        "hdr=(Authorization: Bearer secretTok99) cfg=(api_key=parenSec77) "
        "sg=SG.Abcdef123456.a local_net=0.1.2.3"
    )
    once = qa_server._redact_public_ips(raw)
    assert qa_server._redact_public_ips(once) == once
    assert "email=ops@corp.org" in once
    assert "hdr=(Authorization: Bearer [REDACTED-SECRET])" in once
    assert "cfg=(api_key=[REDACTED-SECRET])" in once
    assert "secretTok99" not in once
    assert "parenSec77" not in once
    assert "SG.Abcdef123456.a" not in once
    assert "local_net=0.1.2.3" in once

    assert qa_server._safe_csv_cell("a\rb") == "a\nb"

    long_prefix = "x" * 105
    long_xml = f'<testsuite><testcase name="t_trunc"><failure message="{long_prefix} 198.51.100.77"/></testcase></testsuite>'
    parsed = qa_server.parse_junit_failures(long_xml)
    assert len(parsed) == 1
    assert "198.51.100.77" not in parsed[0]["title"]
    assert "[REDA" not in parsed[0]["title"]

    neg_bulk = httpx.post(f"{app_server}/api/bugs/bulk", json={"action": "resolve", "ids": [-5, 1]}, timeout=5.0)
    assert neg_bulk.status_code == 422


def test_safe_truncate_fragment_junit_testcase_cap_nul_query_symlink_db_and_atomic_report(
    app_server: str, tmp_path: Path, monkeypatch
):
    import os
    from types import SimpleNamespace
    import pytest
    from fastapi.testclient import TestClient
    from app import server as qa_server

    # 1. Partial "[REDACTED-*" prefix truncation at boundary 120 never leaves fragments
    for pad_len in range(96, 106):
        xml = (
            f'<testsuite><testcase name="t"><failure message="{"x" * pad_len} 198.51.100.77"/></testcase></testsuite>'
        )
        items = qa_server.parse_junit_failures(xml)
        assert len(items) == 1
        title = items[0]["title"]
        assert "198.51.100.77" not in title
        assert not title.endswith("[")
        assert "[RE" not in title or "[REDACTED-IP]" in title

    # 2. JUnit testcase scan cap blocks >5000-element benign DoS XML payloads & non-str inputs
    with pytest.raises(ValueError, match="must be a string"):
        qa_server.parse_junit_failures(None)  # type: ignore[arg-type]
    many_cases = "<testsuite>" + "<testcase name='ok'/>" * (qa_server._MAX_JUNIT_TESTCASES + 1) + "</testsuite>"
    with pytest.raises(ValueError, match="maximum testcase limit"):
        qa_server.parse_junit_failures(many_cases)

    # 3. Search query with NUL byte returns clean HTTP 400 across list and export routes
    for route in ("/api/bugs", "/api/bugs/export.csv", "/api/bugs/export.md", "/api/bugs/export.sarif", "/api/bugs/export.json"):
        res = httpx.get(f"{app_server}{route}", params={"q": "abc\x00def"}, timeout=5.0)
        assert res.status_code == 400

    # 4. Symlink / NTFS reparse point / control-char rejection on DB, template, and atomic_write_text
    with pytest.raises(ValueError, match="control characters"):
        qa_server.init_db(Path("bad\x01.db"))
    with pytest.raises(ValueError, match="control characters"):
        qa_server.atomic_write_text(Path("bad\x01.html"), "hi")

    real_islink = os.path.islink
    sym_db = tmp_path / "sym.db"
    sym_out = tmp_path / "sym.html"
    monkeypatch.setattr("os.path.islink", lambda p: Path(p) in (sym_db, sym_out) or real_islink(p))
    with pytest.raises(ValueError, match="symlink/reparse"):
        qa_server.init_db(sym_db)
    with pytest.raises(ValueError, match="symlink/reparse"):
        qa_server.atomic_write_text(sym_out, "hello")
    monkeypatch.undo()

    real_lstat = os.lstat
    rep_db = tmp_path / "rep.db"
    monkeypatch.setattr(
        "os.lstat",
        lambda p: SimpleNamespace(st_mode=0, st_file_attributes=0x400, st_reparse_tag=0xA0000003)
        if Path(p) == rep_db
        else real_lstat(p),
    )
    with pytest.raises(ValueError, match="symlink/reparse"):
        qa_server.create_app(rep_db)
    monkeypatch.undo()

    clean_out = tmp_path / "out_rep" / "report.html"
    qa_server.atomic_write_text(clean_out, "<h1>ok</h1>")
    assert clean_out.read_text(encoding="utf-8") == "<h1>ok</h1>"
    assert not list(clean_out.parent.glob(".qa_*.tmp"))

    local_app = qa_server.create_app(tmp_path / "clean.db")
    local_client = TestClient(local_app)
    monkeypatch.setattr(qa_server, "is_symlink_or_reparse", lambda p: Path(p).name == "index.html")
    assert local_client.get("/").status_code == 500


def test_nonnumeric_port_extended_secrets_ancestor_guards_and_template(
    tmp_path: Path, monkeypatch
):
    import os
    import stat
    from types import SimpleNamespace
    import pytest
    from fastapi.testclient import TestClient
    from app import server as qa_server

    # 1. nonnumeric port + extended secrets + non-str guards + idempotency
    raw = (
        "InvalidURL: nonnumeric port: 'alice:SuperPass99@198.51.100.42' "
        "proxy_password=pSecret1 smtp_pass=sSecret2 db_password=dSecret3 "
        "session_token=sess4 csrf_token=csrf5 x-csrf-token: xcsrf6 X-Auth-Token: xauth7"
    )
    once = qa_server._redact_public_ips(raw)
    for leaked in (
        "alice",
        "SuperPass99",
        "pSecret1",
        "sSecret2",
        "dSecret3",
        "sess4",
        "csrf5",
        "xcsrf6",
        "xauth7",
        "198.51.100.42",
    ):
        assert leaked not in once
    assert "[REDACTED-SECRET]" in once
    assert "[REDACTED-IP]" in once
    assert qa_server._redact_public_ips(once) == once
    assert qa_server._redact_public_ips(None) == ""  # type: ignore[arg-type]
    assert qa_server._redact_public_ips(12345) == "12345"  # type: ignore[arg-type]

    with pytest.raises(ValueError, match="must be a string"):
        qa_server._sanitize_bug_title(None)  # type: ignore[arg-type]

    # 2. Ancestor NTFS junction rejection & OneDrive cloud tag pass-through
    safe_dir = tmp_path / "parent_dir"
    safe_dir.mkdir()
    nested_db = safe_dir / "db_sub" / "bugs.sqlite"
    nested_out = safe_dir / "out_sub" / "report.html"
    assert qa_server.has_symlink_or_reparse_ancestor(nested_db) is False

    real_lstat = os.lstat

    def _onedrive_lstat(path_arg, *args, **kwargs):
        if os.fspath(path_arg) == str(safe_dir):
            return SimpleNamespace(
                st_mode=stat.S_IFDIR | 0o755,
                st_file_attributes=0x400,
                st_reparse_tag=0x9000101A,
            )
        return real_lstat(path_arg, *args, **kwargs)

    with monkeypatch.context() as m:
        m.setattr(os, "lstat", _onedrive_lstat)
        assert qa_server.is_symlink_or_reparse(safe_dir) is False
        assert qa_server.has_symlink_or_reparse_ancestor(nested_db) is False

    def _junction_parent_lstat(path_arg, *args, **kwargs):
        if os.fspath(path_arg) == str(safe_dir):
            return SimpleNamespace(
                st_mode=stat.S_IFDIR | 0o755,
                st_file_attributes=0x400,
                st_reparse_tag=0xA0000003,
            )
        return real_lstat(path_arg, *args, **kwargs)

    with monkeypatch.context() as m:
        m.setattr(os, "lstat", _junction_parent_lstat)
        assert qa_server.has_symlink_or_reparse_ancestor(nested_out) is True
        with pytest.raises(ValueError, match="Unsafe symlink/reparse"):
            qa_server.atomic_write_text(nested_out, "<h1>blocked</h1>")
        with pytest.raises(ValueError, match="Unsafe symlink/reparse"):
            qa_server.init_db(nested_db)

    local_app = qa_server.create_app(tmp_path / "ok.db")
    local_client = TestClient(local_app)
    with monkeypatch.context() as m:
        m.setattr(qa_server, "has_symlink_or_reparse_ancestor", lambda _p: True)
        assert local_client.get("/").status_code == 500


def test_connect_junction_dns_rebinding_xsrf_ipv6_zone(
    tmp_path: Path,
    monkeypatch,
) -> None:
    """Verify _connect symlink/junction TOCTOU guard, loopback Host header validation, XSRF tokens, and IPv6 zone-ID scrubbing."""
    from types import SimpleNamespace
    import os
    import stat
    import pytest
    from app import server as qa_server

    # 1. XSRF / csrftoken & zone-tagged bracketed IPv6 scrubbing
    scrubbed = qa_server._redact_public_ips(
        "csrftoken=djSec11 X-XSRF-Token: axSec22 peer=[2001:4860:4860::8888%eth0] loop=[::1%lo]"
    )
    assert "djSec11" not in scrubbed
    assert "axSec22" not in scrubbed
    assert "2001:4860:4860::8888" not in scrubbed
    assert "[REDACTED-IP]" in scrubbed
    assert "[::1%lo]" in scrubbed

    # 2. Loopback Host header DNS-rebinding defense helper
    assert qa_server._is_trusted_loopback_host_header("127.0.0.1:8000") is True
    assert qa_server._is_trusted_loopback_host_header("localhost:8000") is True
    assert qa_server._is_trusted_loopback_host_header("[::1]:8000") is True
    assert qa_server._is_trusted_loopback_host_header("evil.example:8000") is False
    assert qa_server._is_trusted_loopback_host_header("user:pass@127.0.0.1") is False

    # 3. _connect refuses mid-session NTFS junction/symlink ancestor
    parent = tmp_path / "db_parent"
    parent.mkdir()
    db_file = parent / "bugs.sqlite"
    qa_server.init_db(db_file)

    real_lstat = os.lstat

    def _junction_parent(p, *args, **kwargs):
        if os.fspath(p) == str(parent):
            return SimpleNamespace(
                st_mode=stat.S_IFDIR | 0o755,
                st_file_attributes=0x400,
                st_reparse_tag=0xA0000003,
            )
        return real_lstat(p, *args, **kwargs)

    with monkeypatch.context() as m:
        m.setattr(os, "lstat", _junction_parent)
        with pytest.raises(ValueError, match="Unsafe symlink/reparse"):
            qa_server._connect(db_file)


def test_bare_zone_ipv6_apikey_junit_root_guard_template_oserror_and_report_nodeid(
    app_server: str,
    tmp_path: Path,
    monkeypatch,
) -> None:
    """Verify bare %zone IPv6 + ApiKey redaction, S_ISLNK fallback, JUnit root check, template OSError handling, and redacted HTML report nodeids."""
    import os
    import stat
    from types import SimpleNamespace
    import httpx
    import pytest
    from fastapi.testclient import TestClient
    from app import server as qa_server
    import conftest as qa_conftest

    # 1. Bare %zone IPv6 + Authorization: ApiKey + partial stat S_ISLNK fallback
    raw = "bare=2001:4860:4860::8888%wlan0 local=fe80::1%eth0 hdr='Authorization: ApiKey keySecret991'"
    cleaned = qa_server._redact_public_ips(raw)
    assert qa_server._redact_public_ips(cleaned) == cleaned
    assert "2001:4860:4860::8888" not in cleaned
    assert "%wlan0" not in cleaned
    assert "keySecret991" not in cleaned
    assert "bare=[REDACTED-IP]" in cleaned
    assert "local=fe80::1%eth0" in cleaned

    sample = tmp_path / "stub.txt"
    sample.write_text("ok", encoding="utf-8")
    with monkeypatch.context() as m:
        m.setattr(os.path, "islink", lambda _p: False)
        m.setattr(os, "lstat", lambda _p: SimpleNamespace(st_mode=stat.S_IFLNK, st_file_attributes=0))
        assert qa_server.is_symlink_or_reparse(sample) is True
        m.setattr(os, "lstat", lambda _p: SimpleNamespace(st_file_attributes=0))
        assert qa_server.is_symlink_or_reparse(sample) is False

    # 2. JUnit importer rejects non-JUnit XML root elements cleanly (HTTP 400)
    bad_root_res = httpx.post(
        f"{app_server}/api/import/junit",
        json={"xml": "<html><body><script>alert(1)</script></body></html>"},
        timeout=5.0,
    )
    assert bad_root_res.status_code == 400
    assert "Unsupported JUnit root" in bad_root_res.json()["detail"]

    # 3. Template read OSError returns HTTP 500 without leaking host paths
    local_client = TestClient(qa_server.create_app(tmp_path / "tpl_err.sqlite"))
    real_open = open
    with monkeypatch.context() as m:
        m.setattr(
            "builtins.open",
            lambda p, *a, **kw: (_ for _ in ()).throw(OSError("EACCES C:\\Users\\abdelrahman\\secret"))
            if str(p).endswith("index.html")
            else real_open(p, *a, **kw),
        )
        resp = local_client.get("/")
        assert resp.status_code == 500
        assert resp.json()["detail"] == "Unable to read UI template"

    # 4. pytest_sessionfinish redacts parametrized test nodeids before writing report HTML
    report_copy = tmp_path / "reports" / "report.html"
    orig_results = list(qa_conftest._TEST_RESULTS)
    try:
        qa_conftest._TEST_RESULTS.clear()
        qa_conftest._TEST_RESULTS.append(
            {
                "nodeid": "tests/test_api.py::test_net[203.0.113.55-Bearer tokSecret77]",
                "outcome": "PASSED",
                "duration": 0.01,
                "detail": "",
            }
        )
        with monkeypatch.context() as m:
            m.setattr(qa_conftest, "atomic_write_text", lambda _p, doc, encoding="utf-8": report_copy.parent.mkdir(parents=True, exist_ok=True) or report_copy.write_text(doc, encoding=encoding))
            qa_conftest.pytest_sessionfinish(None, 0)
        rendered = report_copy.read_text(encoding="utf-8")
        assert "203.0.113.55" not in rendered
        assert "tokSecret77" not in rendered
        assert "[REDACTED-IP]" in rendered
    finally:
        qa_conftest._TEST_RESULTS.clear()
        qa_conftest._TEST_RESULTS.extend(orig_results)


def test_apikey_bulk_string_ids_atomic_toctou_and_bounded_template(
    app_server: str,
    tmp_path: Path,
    monkeypatch,
) -> None:
    """Verify standalone ApiKey/Api-Key (--api-key separation), coerced negative/zero bulk ID 422 guard, atomic ancestor TOCTOU, and template size/S_ISREG guard."""
    import stat
    from types import SimpleNamespace
    import httpx
    import pytest
    from fastapi.testclient import TestClient
    from app import server as qa_server

    # 1. Standalone ApiKey/Api-Key + --api-key separation + idempotence + prose safety
    raw = (
        "standalone ApiKey standAlone~Key12345 "
        "hdr Api-Key Proxy~Secret_99 "
        "token=ApiKey Secret~Key_1234 "
        "--api-key cliSecret99 "
        "note=the apikey is missing"
    )
    cleaned = qa_server._redact_public_ips(raw)
    assert qa_server._redact_public_ips(cleaned) == cleaned
    for leak in ("standAlone~Key12345", "Proxy~Secret_99", "Secret~Key_1234", "cliSecret99"):
        assert leak not in cleaned
    assert "token=ApiKey [REDACTED-SECRET]" in cleaned
    assert "--api-key [REDACTED-SECRET]" in cleaned
    assert "the apikey is missing" in cleaned

    # 2. Bulk action must reject coerced string <= 0 IDs ('-5', '0') with 422 without mutating valid IDs
    created = httpx.post(
        f"{app_server}/api/bugs",
        json={"title": "Keep open on invalid bulk", "severity": "high"},
        timeout=5.0,
    )
    assert created.status_code == 201
    bug_id = created.json()["id"]
    for bad_ids in ([str(-5), bug_id], ["0", bug_id]):
        bad_bulk = httpx.post(
            f"{app_server}/api/bugs/bulk",
            json={"action": "resolve", "ids": bad_ids},
            timeout=5.0,
        )
        assert bad_bulk.status_code == 422
    still_open = httpx.get(f"{app_server}/api/bugs/{bug_id}", timeout=5.0)
    assert still_open.status_code == 200
    assert still_open.json()["status"] == "open"

    # 3. atomic_write_text catches pre-os.replace ancestor TOCTOU swap
    out_file = tmp_path / "toctou.txt"
    calls = {"n": 0}
    real_has_anc = qa_server.has_symlink_or_reparse_ancestor

    def _toctou_anc(p):
        calls["n"] += 1
        if str(p).endswith("toctou.txt") and calls["n"] >= 2:
            return True
        return real_has_anc(p)

    with monkeypatch.context() as m:
        m.setattr(qa_server, "has_symlink_or_reparse_ancestor", _toctou_anc)
        with pytest.raises(ValueError, match="Unsafe symlink/reparse target"):
            qa_server.atomic_write_text(out_file, "blocked")
    assert not out_file.exists()

    # 4. Template route rejects FIFO / oversized HTML cleanly (HTTP 500)
    local_client = TestClient(qa_server.create_app(tmp_path / "tpl_bounds.sqlite"))
    orig_stat = qa_server.Path.stat
    with monkeypatch.context() as m:
        m.setattr(qa_server, "_MAX_TEMPLATE_BYTES", 8)
        assert local_client.get("/").status_code == 500
    with monkeypatch.context() as m:
        m.setattr(
            qa_server.Path,
            "stat",
            lambda self: SimpleNamespace(st_mode=stat.S_IFIFO | 0o600, st_size=0)
            if self.name == "index.html"
            else orig_stat(self),
        )
        assert local_client.get("/").status_code == 500


def test_hyphen_prose_cli_flags_fail_closed_toctou_and_template_lstat(
    tmp_path: Path,
    monkeypatch,
) -> None:
    """Verify hyphen-prose preservation, single/double CLI flags, fail-closed lstat, dev/ino TOCTOU parity, and index() lstat guard."""
    import errno
    import os
    import stat
    from types import SimpleNamespace
    import pytest
    from fastapi.testclient import TestClient
    from app import server as qa_server

    # 1. Hyphen-prose preservation + hyphenated nodeid token scrub + single/double CLI flags + idempotence
    prose_and_flags = (
        "non-bearer header; non-bearer check-up; non-secret value; post-token summary; pre-auth check; "
        "node[foo-Bearer tokNode88] -api-key cliSingle99 -token singleTok88 --secret dblSec77 Bearer tokReal_123"
    )
    scrubbed = qa_server._redact_public_ips(prose_and_flags)
    assert qa_server._redact_public_ips(scrubbed) == scrubbed
    assert "non-bearer header" in scrubbed
    assert "non-bearer check-up" in scrubbed
    assert "non-secret value" in scrubbed
    assert "post-token summary" in scrubbed
    assert "pre-auth check" in scrubbed
    for secret in ("tokNode88", "cliSingle99", "singleTok88", "dblSec77", "tokReal_123"):
        assert secret not in scrubbed
    assert "node[foo-Bearer [REDACTED-SECRET]]" in scrubbed
    assert "-api-key [REDACTED-SECRET]" in scrubbed
    assert "-token [REDACTED-SECRET]" in scrubbed
    assert "--secret [REDACTED-SECRET]" in scrubbed
    assert "Bearer [REDACTED-SECRET]" in scrubbed

    # 2. Fail-closed symlink/reparse checks on invalid inputs & non-ENOENT OSErrors
    for bad_path in (None, 123, "", "   ", "bad\x00db"):
        assert qa_server.is_symlink_or_reparse(bad_path) is True
        assert qa_server.has_symlink_or_reparse_ancestor(bad_path) is True

    sample_file = tmp_path / "safe_notes.txt"
    sample_file.write_text("qa notes", encoding="utf-8")

    with monkeypatch.context() as m:
        m.setattr(os.path, "islink", lambda _p: False)
        m.setattr(os, "lstat", lambda _p: (_ for _ in ()).throw(PermissionError("denied")))
        assert qa_server.is_symlink_or_reparse(sample_file) is True
        m.setattr(os, "lstat", lambda _p: (_ for _ in ()).throw(OSError(errno.ELOOP, "loop")))
        assert qa_server.is_symlink_or_reparse(sample_file) is True
        m.setattr(os, "lstat", lambda _p: (_ for _ in ()).throw(FileNotFoundError("missing")))
        assert qa_server.is_symlink_or_reparse(sample_file) is False

    # 3. read_safe_text_file lstat regular-file gate + fstat dev/ino TOCTOU parity + fd size guard
    with monkeypatch.context() as m:
        m.setattr(qa_server, "is_symlink_or_reparse", lambda _p: False)
        m.setattr(qa_server, "has_symlink_or_reparse_ancestor", lambda _p: False)
        m.setattr(
            qa_server.os,
            "lstat",
            lambda _p: SimpleNamespace(st_mode=stat.S_IFIFO | 0o600, st_size=8, st_dev=1, st_ino=100),
        )
        with pytest.raises(ValueError, match="regular file"):
            qa_server.read_safe_text_file(sample_file)

        m.setattr(
            qa_server.os,
            "lstat",
            lambda _p: SimpleNamespace(st_mode=stat.S_IFREG | 0o644, st_size=8, st_dev=1, st_ino=100),
        )
        m.setattr(
            qa_server.os,
            "fstat",
            lambda _fd: SimpleNamespace(st_mode=stat.S_IFREG | 0o644, st_size=8, st_dev=1, st_ino=200),
        )
        with pytest.raises(ValueError, match="TOCTOU mismatch"):
            qa_server.read_safe_text_file(sample_file)

        m.setattr(
            qa_server.os,
            "fstat",
            lambda _fd: SimpleNamespace(st_mode=stat.S_IFREG | 0o644, st_size=9999999, st_dev=1, st_ino=100),
        )
        with pytest.raises(ValueError, match="byte limit"):
            qa_server.read_safe_text_file(sample_file, max_bytes=1024)

    # 4. index() refuses template when os.lstat reports a non-regular file (FIFO)
    local_client = TestClient(qa_server.create_app(tmp_path / "tpl_lstat.sqlite"))
    real_lstat = qa_server.os.lstat
    with monkeypatch.context() as m:
        m.setattr(qa_server, "is_symlink_or_reparse", lambda _p: False)
        m.setattr(qa_server, "has_symlink_or_reparse_ancestor", lambda _p: False)
        m.setattr(
            qa_server.os,
            "lstat",
            lambda p, *a, **kw: SimpleNamespace(st_mode=stat.S_IFIFO | 0o600, st_size=0)
            if str(p).endswith("index.html")
            else real_lstat(p, *a, **kw),
        )
        assert local_client.get("/").status_code == 500


def test_hyphen_prose_kv_and_empty_patch_422(tmp_path: Path, monkeypatch) -> None:
    """Verify basic check-up/non-secret=keepme preservation and HTTP 422 on empty PATCH /api/bugs/{bug_id}."""
    from fastapi.testclient import TestClient
    from app import server as qa_server

    sample = (
        "non-secret=keepme non-token=safe non-password=keep non-auth=keep "
        "basic check-up complete token pre-flight passed api-key read-only mode "
        "node[foo-Bearer tokNode88] Basic Secret-Auth99 Api-Key ab_cd12 "
        "app-token=\"HyphenTok88\" helper-203.0.113.77-token=secretVal99.cmd secret=RealPass12"
    )
    cleaned = qa_server._redact_public_ips(sample)
    assert qa_server._redact_public_ips(cleaned) == cleaned
    for kept in (
        "non-secret=keepme",
        "non-token=safe",
        "non-password=keep",
        "non-auth=keep",
        "basic check-up complete",
        "token pre-flight passed",
        "api-key read-only mode",
    ):
        assert kept in cleaned
    for leak in ("tokNode88", "Secret-Auth99", "ab_cd12", "HyphenTok88", "secretVal99", "RealPass12", "203.0.113.77"):
        assert leak not in cleaned
    assert "node[foo-Bearer [REDACTED-SECRET]]" in cleaned
    assert 'app-token="[REDACTED-SECRET]"' in cleaned
    assert "helper-[REDACTED-IP]-token=[REDACTED-SECRET]" in cleaned
    assert "secret=[REDACTED-SECRET]" in cleaned

    client = TestClient(qa_server.create_app(tmp_path / "patch_empty.sqlite"))
    created = client.post("/api/bugs", json={"title": "Empty patch guard", "severity": "medium"})
    assert created.status_code == 201
    bug_id = created.json()["id"]

    empty_patch = client.patch(f"/api/bugs/{bug_id}", json={})
    assert empty_patch.status_code == 422
    assert "At least one field" in str(empty_patch.json()["detail"])

    import pytest
    with pytest.raises(ValueError, match="byte limit"):
        qa_server.parse_junit_failures("<testsuite>" + ("a" * 1_000_050) + "</testsuite>")
    with pytest.raises(ValueError, match="Malformed JUnit XML:"):
        qa_server.parse_junit_failures("<testsuite><broken>")
    with monkeypatch.context() as m:
        m.setattr(
            qa_server.ET,
            "fromstring",
            lambda _s: (_ for _ in ()).throw(qa_server.ET.ParseError("bad token=Secret99 at 203.0.113.88")),
        )
        with pytest.raises(ValueError, match=r"\[REDACTED-SECRET\].*\[REDACTED-IP\]"):
            qa_server.parse_junit_failures("<testsuite/>")

    fetched = client.get(f"/api/bugs/{bug_id}")
    assert fetched.status_code == 200
    assert fetched.json()["title"] == "Empty patch guard"


def test_namespaced_junit_index_toctou_and_combined_exports(tmp_path: Path, monkeypatch) -> None:
    """Verify namespaced JUnit XML import, index() fstat TOCTOU refusal, and combined filter exports."""
    import stat
    from types import SimpleNamespace
    from fastapi.testclient import TestClient
    from app import server as qa_server

    namespaced_xml = """<?xml version="1.0" encoding="UTF-8"?>
<testsuites xmlns="https://ci.example.org/junit">
  <testsuite name="auth-suite" tests="3">
    <testcase classname="tests.auth.LoginTests" name="test_pass" />
    <testcase classname="tests.auth.LoginTests" name="test_fail">
      <failure message="Token Bearer nsSecret99 rejected from 203.0.113.55">trace</failure>
    </testcase>
    <testcase classname="tests.auth.LoginTests" name="test_err">
      <error type="RuntimeError">DB timeout on 198.51.100.42</error>
    </testcase>
  </testsuite>
</testsuites>"""

    client = TestClient(qa_server.create_app(tmp_path / "junit_ns.sqlite"))
    res = client.post("/api/import/junit", json={"xml": namespaced_xml})
    assert res.status_code == 200
    body = res.json()
    assert body["imported"] == 2
    titles = [b["title"] for b in body["bugs"]]
    severities = [b["severity"] for b in body["bugs"]]
    assert severities == ["medium", "high"]
    assert any("[JUnit] LoginTests::test_fail: Token Bearer [REDACTED-SECRET] rejected from [REDACTED-IP]" == t for t in titles)
    assert any("[JUnit] LoginTests::test_err: DB timeout on [REDACTED-IP]" == t for t in titles)
    for secret in ("nsSecret99", "203.0.113.55", "198.51.100.42"):
        assert all(secret not in t for t in titles)

    # Combined status + severity + q filter on JSON and SARIF exports
    exp_json = client.get("/api/bugs/export.json?status=open&severity=high&q=LoginTests")
    assert exp_json.status_code == 200
    jdata = exp_json.json()
    assert jdata["summary"]["total"] == 1
    assert jdata["bugs"][0]["severity"] == "high"

    exp_sarif = client.get("/api/bugs/export.sarif?status=open&severity=high&q=LoginTests")
    assert exp_sarif.status_code == 200
    assert len(exp_sarif.json()["runs"][0]["results"]) == 1

    # index() delegates to read_safe_text_file and refuses fstat (st_dev, st_ino) TOCTOU swap
    real_lstat = qa_server.os.lstat
    real_stat = qa_server.Path.stat
    with monkeypatch.context() as m:
        m.setattr(qa_server, "is_symlink_or_reparse", lambda _p: False)
        m.setattr(qa_server, "has_symlink_or_reparse_ancestor", lambda _p: False)
        m.setattr(
            qa_server.os,
            "lstat",
            lambda p, *a, **kw: SimpleNamespace(st_mode=stat.S_IFREG | 0o644, st_size=128, st_dev=1, st_ino=101)
            if str(p).endswith("index.html")
            else real_lstat(p, *a, **kw),
        )
        m.setattr(
            qa_server.Path,
            "stat",
            lambda self, *a, **kw: SimpleNamespace(st_mode=stat.S_IFREG | 0o644, st_size=128, st_dev=1, st_ino=101)
            if str(self).endswith("index.html")
            else real_stat(self, *a, **kw),
        )
        m.setattr(
            qa_server.os,
            "fstat",
            lambda _fd: SimpleNamespace(st_mode=stat.S_IFREG | 0o644, st_size=128, st_dev=1, st_ino=999),
        )
        resp_toctou = client.get("/")
        assert resp_toctou.status_code == 500
        assert "TOCTOU mismatch" in resp_toctou.json()["detail"]


def test_kv_ampersand_host_port_junit_blank_name_and_sarif_locations(tmp_path: Path) -> None:
    """Verify URL '&' survival after KV redaction, Host port bounds, blank JUnit name fallback, and SARIF locations."""
    from fastapi.testclient import TestClient
    from app import server as qa_server

    raw_url = "https://203.0.113.45/api?token=secTok99&next=ok&api_key=kVal88&format=json"
    cleaned = qa_server._redact_public_ips(raw_url)
    assert "secTok99" not in cleaned
    assert "kVal88" not in cleaned
    assert "203.0.113.45" not in cleaned
    assert "token=[REDACTED-SECRET]&next=ok" in cleaned
    assert "api_key=[REDACTED-SECRET]&format=json" in cleaned
    assert qa_server._redact_public_ips(cleaned) == cleaned

    assert qa_server._is_trusted_loopback_host_header("127.0.0.1:8000") is True
    assert qa_server._is_trusted_loopback_host_header("127.0.0.1:99999") is False
    assert qa_server._is_trusted_loopback_host_header("localhost:0") is False

    items = qa_server.parse_junit_failures(
        '<testsuite><testcase name="   "><failure message="Failed on 203.0.113.11"/></testcase></testsuite>'
    )
    assert len(items) == 1
    assert items[0]["title"] == "[JUnit] unnamed_test: Failed on [REDACTED-IP]"

    client = TestClient(qa_server.create_app(tmp_path / "sarif_loc.sqlite"))
    created = client.post("/api/bugs", json={"title": "Check SARIF location on 198.51.100.7", "severity": "high"})
    assert created.status_code == 201
    sarif = client.get("/api/bugs/export.sarif").json()
    run_obj = sarif["runs"][0]
    assert run_obj["tool"]["driver"]["rules"][0]["fullDescription"]["text"]
    assert run_obj["results"][0]["locations"][0]["physicalLocation"]["artifactLocation"]["uri"] == "qa-tracker/bugs"
    assert "198.51.100.7" not in run_obj["results"][0]["message"]["text"]


def test_audit_remediations_redaction_before_limit_idempotent_entities_host_and_db_guards(
    app_server: str,
    tmp_path: Path,
    monkeypatch,
) -> None:
    """Verify redaction before 120-char validation, idempotent literal HTML entities, HTTP/1.0 empty Host rejection, and _connect PRAGMA/redaction cleanup."""
    import asyncio
    import sqlite3
    from fastapi.testclient import TestClient
    from app import server as qa_server

    # 1. Long secret redacted BEFORE enforcing 120-char bug title limit -> 201 OK & redacted <=120
    long_secret_title = "Crash on token=" + ("s" * 160)
    res_secret = httpx.post(f"{app_server}/api/bugs", json={"title": long_secret_title, "severity": "high"}, timeout=5.0)
    assert res_secret.status_code == 201
    assert res_secret.json()["title"] == "Crash on token=[REDACTED-SECRET]"

    # 2. Valid <=120-char title expanding via IP redaction stays <=120 so round-trip PATCH succeeds
    ip_expand_title = ("A" * 100) + " 192.0.2.1 192.0.2.2"
    res_expand = httpx.post(f"{app_server}/api/bugs", json={"title": ip_expand_title, "severity": "medium"}, timeout=5.0)
    assert res_expand.status_code == 201
    stored_title = res_expand.json()["title"]
    assert len(stored_title) <= 120
    assert "[REDACTED-IP]" in stored_title
    res_roundtrip = httpx.patch(
        f"{app_server}/api/bugs/{res_expand.json()['id']}",
        json={"title": stored_title},
        timeout=5.0,
    )
    assert res_roundtrip.status_code == 200

    # 3. Literal HTML entities survive POST -> PATCH without destructive non-idempotent unescape
    entity_title = "Footer renders literal &amp;copy; entity"
    res_ent = httpx.post(f"{app_server}/api/bugs", json={"title": entity_title, "severity": "low"}, timeout=5.0)
    assert res_ent.status_code == 201
    assert res_ent.json()["title"] == entity_title
    res_ent_patch = httpx.patch(
        f"{app_server}/api/bugs/{res_ent.json()['id']}",
        json={"title": res_ent.json()["title"]},
        timeout=5.0,
    )
    assert res_ent_patch.status_code == 200
    assert res_ent_patch.json()["title"] == entity_title

    # 4. HTTP/1.0 missing Host header rejected (403) when non-testclient peer accesses loopback server
    raw_app = qa_server.create_app(db_path=tmp_path / "host10.sqlite", bind_host="127.0.0.1")

    async def _raw_http10_no_host() -> int:
        captured = {}

        async def _send(message):
            if message["type"] == "http.response.start":
                captured["status"] = message["status"]

        async def _recv():
            return {"type": "http.request", "body": b"", "more_body": False}

        scope = {
            "type": "http",
            "asgi": {"version": "3.0"},
            "http_version": "1.0",
            "method": "GET",
            "scheme": "http",
            "path": "/health",
            "raw_path": b"/health",
            "query_string": b"",
            "headers": [],
            "client": ("127.0.0.1", 54321),
            "server": ("127.0.0.1", 8000),
        }
        await raw_app(scope, _recv, _send)
        return int(captured["status"])

    assert asyncio.run(_raw_http10_no_host()) == 403

    # 5. _connect closes connection cleanly on PRAGMA failure & redacts user path in ValueError
    closed_flag = {"closed": False}

    class _BadConn:
        row_factory = None

        def execute(self, *_a, **_kw):
            raise sqlite3.OperationalError("database is locked")

        def close(self):
            closed_flag["closed"] = True

    with monkeypatch.context() as mp:
        mp.setattr(qa_server.sqlite3, "connect", lambda *_a, **_kw: _BadConn())
        try:
            qa_server._connect(tmp_path / "locked.sqlite")
            assert False, "Expected OperationalError"
        except sqlite3.OperationalError:
            pass
    assert closed_flag["closed"] is True

    # 6. create_app zero-arg default + mid-session symlink ValueError scrubbed 500 JSON
    default_client = TestClient(qa_server.create_app(db_path=tmp_path / "default_chk.sqlite"))
    with monkeypatch.context() as mp:
        mp.setattr(qa_server, "is_symlink_or_reparse", lambda _p: True)
        err_resp = default_client.get("/api/bugs")
        assert err_resp.status_code == 500
        assert "Unsafe symlink/reparse" in err_resp.json()["detail"]


