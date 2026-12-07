"""Minimal FastAPI + SQLite (WAL) Bug & Triage Tracker for QA Playwright & API testing."""

from __future__ import annotations

import csv
import html
import io
import ipaddress
import json
import re
import sqlite3
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Literal, Optional, Union

from fastapi import FastAPI, HTTPException, Path as ApiPath, Query, Request
from fastapi.responses import HTMLResponse, JSONResponse, Response
from pydantic import BaseModel, Field, field_validator, model_validator

Severity = Literal["low", "medium", "high", "critical"]
Status = Literal["open", "resolved"]

_TEMPLATES_DIR = Path(__file__).resolve().parent.parent / "templates"
_IPV4_RE = re.compile(r"\b(?:(?:25[0-5]|2[0-4]\d|1?\d?\d)\.){3}(?:25[0-5]|2[0-4]\d|1?\d?\d)\b")
_BRACKETED_IPV6_RE = re.compile(r"\[([0-9A-Fa-f:.]{2,45})\]")
_BARE_IPV6_RE = re.compile(r"(?<![A-Za-z0-9:.])((?:[0-9A-Fa-f]{0,4}:){2,7}[0-9A-Fa-f:.]{0,15})(?![A-Za-z0-9:.])")
_URL_CRED_RE = re.compile(r"(?i)\b([a-z][a-z0-9+.-]{0,15}://)([^/\s:@]+(?::[^/\s@]*)?@)")
_BEARER_RE = re.compile(
    r"(?i)("
    r"\b(?:proxy-)?authorization[\"']?\s*:\s*[\"']?(?:(?:bearer|basic|token)\s+)?"
    r"|\b(?:x-goog-api-key|x-api-key|api-key)[\"']?\s*:\s*[\"']?"
    r"|\bbearer\s+"
    r"|\b(?:basic|token)\s+(?=(?-i:[A-Za-z0-9._\-~+/=]*(?:[\d_\-~+/=]|[a-z][A-Z]|[A-Z]{2,}[a-z0-9])|[A-Za-z0-9]{12,}))"
    r")(?!\[REDACTED\b|(?:bearer|basic|token)\s+\[REDACTED\b)([^\s,;'\"]+)"
)
_SECRET_KV_RE = re.compile(
    r"(?i)(--(?:x-api-key|x-goog-api-key|apikey|api[_-]?key|access[_-]?token|refresh[_-]?token|auth[_-]?token|client[_-]?secret|token|secret(?:[_-]?key)?|password|passwd|pwd|auth)"
    r"(?:[\"']?\s*[:=]\s*[\"']?|\s+(?![\"']?\[REDACTED\b))"
    r"|\b(?:x-api-key|x-goog-api-key|apikey|api[_-]?key|access[_-]?token|refresh[_-]?token|auth[_-]?token|client[_-]?secret|token|secret(?:[_-]?key)?|password|passwd|pwd|auth)[\"']?\s*[:=]\s*[\"']?)"
    r"(?!\[REDACTED\b)([^\s,;\'\"]+)"
)
_TOKEN_RE = re.compile(
    r"\b(?:sk-(?:ant-|proj-|live-|test-)?[A-Za-z0-9_-]{12,}"
    r"|gsk_[A-Za-z0-9_-]{12,}"
    r"|pplx-[A-Za-z0-9_-]{12,}"
    r"|nvapi-[A-Za-z0-9_-]{12,}"
    r"|csk-[A-Za-z0-9_-]{12,}"
    r"|AQ\.[A-Za-z0-9_-]{12,}"
    r"|SG\.[A-Za-z0-9_-]{12,}"
    r"|hf_[A-Za-z0-9_-]{12,}"
    r"|github_pat_[A-Za-z0-9_]{12,}"
    r"|gh[pousr]_[A-Za-z0-9_-]{12,}"
    r"|xox[baprs]-[A-Za-z0-9-]{10,}"
    r"|AIza[0-9A-Za-z_-]{16,}"
    r"|AKIA[0-9A-Z]{16})\b"
)
_WIN_USER_PATH_RE = re.compile(
    r"([A-Za-z]:[\\/]+Users[\\/]+)(?!(?:Public|Default(?:\s+User)?|All Users|<USER>|\[REDACTED-USER\])(?:[\\/;>\"']|$))([^\\/:*?\"<>|\r\n';]+)",
    re.IGNORECASE,
)
_LINUX_HOME_PATH_RE = re.compile(
    r"(/home/)(?!(?:<USER>|linuxbrew|\[REDACTED-USER\])(?:/|;|>|$))([^/\s\\:*?\"<>|\r\n';]+)"
)
_LOCAL_IPV4_NETS = (
    ipaddress.ip_network("10.0.0.0/8"),
    ipaddress.ip_network("172.16.0.0/12"),
    ipaddress.ip_network("192.168.0.0/16"),
    ipaddress.ip_network("127.0.0.0/8"),
    ipaddress.ip_network("169.254.0.0/16"),
)
_LOCAL_IPV6_NETS = (
    ipaddress.ip_network("::1/128"),
    ipaddress.ip_network("fe80::/10"),
    ipaddress.ip_network("fc00::/7"),
)


def _is_local_ip(addr: Union[ipaddress.IPv4Address, ipaddress.IPv6Address]) -> bool:
    if addr.is_unspecified:
        return True
    if isinstance(addr, ipaddress.IPv6Address):
        if addr.ipv4_mapped is not None:
            return any(addr.ipv4_mapped in net for net in _LOCAL_IPV4_NETS)
        return any(addr in net for net in _LOCAL_IPV6_NETS)
    return any(addr in net for net in _LOCAL_IPV4_NETS)


def _redact_public_ips(text: str) -> str:
    """Mask URL credentials, Bearer/API tokens, Windows/Linux user paths, and non-local IPv4/IPv6."""
    if not text:
        return ""
    cleaned = _URL_CRED_RE.sub(r"\1[REDACTED-SECRET]@", text)
    cleaned = _BEARER_RE.sub(r"\1[REDACTED-SECRET]", cleaned)
    cleaned = _SECRET_KV_RE.sub(r"\1[REDACTED-SECRET]", cleaned)
    cleaned = _TOKEN_RE.sub("[REDACTED-SECRET]", cleaned)
    cleaned = _WIN_USER_PATH_RE.sub(r"\1[REDACTED-USER]", cleaned)
    cleaned = _LINUX_HOME_PATH_RE.sub(r"\1[REDACTED-USER]", cleaned)

    def _sub_v6(match: re.Match[str]) -> str:
        raw_ip = match.group(1)
        try:
            addr = ipaddress.ip_address(raw_ip)
        except ValueError:
            return match.group(0)
        return match.group(0) if _is_local_ip(addr) else "[REDACTED-IP]"

    def _sub_v4(match: re.Match[str]) -> str:
        raw_ip = match.group(0)
        try:
            addr = ipaddress.ip_address(raw_ip)
        except ValueError:
            return raw_ip
        return raw_ip if _is_local_ip(addr) else "[REDACTED-IP]"

    cleaned = _BRACKETED_IPV6_RE.sub(_sub_v6, cleaned)
    cleaned = _BARE_IPV6_RE.sub(_sub_v6, cleaned)
    return _IPV4_RE.sub(_sub_v4, cleaned)


_CTRL_CHARS_RE = re.compile(r"[\x01-\x1f\x7f]+")


def _sanitize_bug_title(value: str) -> str:
    """Reject NUL bytes, flatten control characters, and verify non-blank content after HTML unescaping."""
    if "\x00" in value:
        raise ValueError("Title cannot contain NUL bytes")
    cleaned = _CTRL_CHARS_RE.sub(" ", value).strip()
    if not cleaned or not html.unescape(cleaned).strip():
        raise ValueError("Title cannot be blank")
    return cleaned


class BugCreate(BaseModel):
    title: str = Field(..., min_length=1, max_length=120)
    severity: Severity = "medium"

    @field_validator("title")
    @classmethod
    def strip_and_require_non_empty(cls, value: str) -> str:
        return _sanitize_bug_title(value)


class BugUpdate(BaseModel):
    status: Optional[Status] = None
    title: Optional[str] = Field(default=None, min_length=1, max_length=120)
    severity: Optional[Severity] = None

    @field_validator("title")
    @classmethod
    def strip_optional_title(cls, value: Optional[str]) -> Optional[str]:
        if value is None:
            return None
        return _sanitize_bug_title(value)

    @model_validator(mode="after")
    def require_any_field(self) -> "BugUpdate":
        if self.status is None and self.title is None and self.severity is None:
            raise ValueError("At least one field (status, title, severity) must be provided")
        return self


class BugBulkAction(BaseModel):
    action: Literal["resolve", "reopen", "delete"]
    ids: list[int] = Field(..., min_length=1, max_length=200)


class JUnitImportRequest(BaseModel):
    xml: str = Field(..., min_length=1, max_length=1_000_000)


_XXE_DECL_RE = re.compile(r"<!\s*(?:DOCTYPE|ENTITY|ELEMENT|ATTLIST|NOTATION)\b", re.IGNORECASE)
_MAX_JUNIT_FAILURES = 500


def parse_junit_failures(xml_text: str) -> list[dict[str, str]]:
    """Safely parse JUnit XML failures/errors while blocking DOCTYPE/ENTITY XXE declarations."""
    if "\x00" in (xml_text or ""):
        raise ValueError("Malformed JUnit XML: NUL byte rejected")
    raw = (xml_text or "").strip()
    if not raw:
        raise ValueError("JUnit XML payload must not be empty")
    if _XXE_DECL_RE.search(raw):
        raise ValueError("DOCTYPE and ENTITY declarations are rejected (XXE guard)")
    try:
        root = ET.fromstring(raw)
    except ET.ParseError as exc:
        raise ValueError(f"Malformed JUnit XML: {exc}") from exc

    extracted: list[dict[str, str]] = []
    for tc in root.iter("testcase"):
        tc_name = (tc.attrib.get("name") or "unnamed_test").strip()
        cls_name = (tc.attrib.get("classname") or "").strip()
        prefix = f"{cls_name.split('.')[-1]}::{tc_name}" if cls_name else tc_name
        err_el = tc.find("error")
        fail_el = tc.find("failure")
        issue_el = err_el if err_el is not None else fail_el
        if issue_el is None:
            continue
        if len(extracted) >= _MAX_JUNIT_FAILURES:
            raise ValueError(f"JUnit XML exceeds maximum failure import limit ({_MAX_JUNIT_FAILURES})")
        sev: Severity = "high" if err_el is not None else "medium"
        raw_attr_msg = (issue_el.attrib.get("message") or "").strip()
        body_lines = (issue_el.text or "").strip().splitlines()
        raw_body_msg = body_lines[0].strip() if body_lines else ""
        msg = raw_attr_msg or raw_body_msg or "Test failed"
        normalized = _CTRL_CHARS_RE.sub(" ", f"[JUnit] {prefix}: {msg}").strip()
        safe_title = _redact_public_ips(normalized)[:120]
        extracted.append({"title": safe_title, "severity": sev})
    return extracted


def _connect(db_path: Path) -> sqlite3.Connection:
    conn = sqlite3.connect(str(db_path), timeout=5.0, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL;")
    conn.execute("PRAGMA busy_timeout=5000;")
    return conn


def _safe_csv_cell(value: object) -> str:
    """Neutralize spreadsheet formula-injection prefixes, normalize CRLF, and redact public IPs/secrets."""
    text = _redact_public_ips(str(value if value is not None else "")).replace("\r\n", "\n")
    stripped = text.lstrip()
    if text and (text[0] in ("\t", "\r", "\n", "\v", "\f") or (stripped and stripped[0] in ("=", "+", "-", "@"))):
        return "'" + text
    return text


def _md_cell(value: object) -> str:
    """Escape Markdown table cells while redacting secrets and public IPs."""
    text = _redact_public_ips(str(value if value is not None else ""))
    return text.replace("\r", " ").replace("\n", " ").replace("|", "\\|").replace("`", "\\`")


def _query_filtered_bugs(
    db_path: Path,
    status: Optional[Status],
    severity: Optional[Severity],
    q: Optional[str],
) -> list[sqlite3.Row]:
    conn = _connect(db_path)
    try:
        where_sql, params = _build_filter_sql(status, severity, q)
        return conn.execute(
            f"SELECT id, title, severity, status, created_at FROM bugs {where_sql} ORDER BY id ASC",
            tuple(params),
        ).fetchall()
    finally:
        conn.close()


def _build_filter_sql(
    status: Optional[Status],
    severity: Optional[Severity],
    q: Optional[str],
) -> tuple[str, list[object]]:
    clauses: list[str] = []
    params: list[object] = []
    if status:
        clauses.append("status = ?")
        params.append(status)
    if severity:
        clauses.append("severity = ?")
        params.append(severity)
    if q and q.strip():
        escaped_q = (
            q.strip()
            .lower()
            .replace("\\", "\\\\")
            .replace("%", "\\%")
            .replace("_", "\\_")
        )
        clauses.append("LOWER(title) LIKE ? ESCAPE '\\'")
        params.append(f"%{escaped_q}%")
    where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""
    return where_sql, params


def init_db(db_path: Path) -> None:
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = _connect(db_path)
    try:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS bugs (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                title TEXT NOT NULL,
                severity TEXT NOT NULL,
                status TEXT NOT NULL DEFAULT 'open',
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
            """
        )
        conn.commit()
    finally:
        conn.close()


def create_app(db_path: Path) -> FastAPI:
    init_db(db_path)
    app = FastAPI(title="QA Bug Tracker API", version="1.1.0")

    @app.middleware("http")
    async def add_security_headers(request: Request, call_next):
        response = await call_next(request)
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("X-Frame-Options", "DENY")
        response.headers.setdefault("Referrer-Policy", "no-referrer")
        response.headers.setdefault("Permissions-Policy", "camera=(), microphone=(), geolocation=()")
        response.headers.setdefault("Cross-Origin-Opener-Policy", "same-origin")
        response.headers.setdefault("Cross-Origin-Resource-Policy", "same-origin")
        response.headers.setdefault("X-Permitted-Cross-Domain-Policies", "none")
        response.headers.setdefault("Cache-Control", "no-store")
        if not request.url.path.startswith(("/docs", "/redoc", "/openapi.json")):
            response.headers.setdefault(
                "Content-Security-Policy",
                "default-src 'self'; img-src 'self' data:; style-src 'self' 'unsafe-inline'; "
                "script-src 'self' 'unsafe-inline'; frame-ancestors 'none'; object-src 'none'; base-uri 'self'",
            )
        return response

    @app.get("/health")
    def health():
        return {"status": "ok"}

    @app.get("/", response_class=HTMLResponse)
    def index():
        template_path = _TEMPLATES_DIR / "index.html"
        return HTMLResponse(content=template_path.read_text(encoding="utf-8"))

    @app.get("/api/stats")
    def bug_stats():
        conn = _connect(db_path)
        try:
            by_status = {"open": 0, "resolved": 0}
            for row in conn.execute("SELECT status, COUNT(*) AS cnt FROM bugs GROUP BY status"):
                if row["status"] in by_status:
                    by_status[row["status"]] = int(row["cnt"])
            by_severity = {"low": 0, "medium": 0, "high": 0, "critical": 0}
            for row in conn.execute("SELECT severity, COUNT(*) AS cnt FROM bugs GROUP BY severity"):
                if row["severity"] in by_severity:
                    by_severity[row["severity"]] = int(row["cnt"])
            return {
                "total": by_status["open"] + by_status["resolved"],
                "open": by_status["open"],
                "resolved": by_status["resolved"],
                "by_severity": by_severity,
            }
        finally:
            conn.close()

    @app.get("/api/bugs/export.csv")
    def export_bugs_csv(
        status: Optional[Status] = Query(default=None),
        severity: Optional[Severity] = Query(default=None),
        q: Optional[str] = Query(default=None, max_length=120),
        bom: bool = Query(default=False),
    ):
        rows = _query_filtered_bugs(db_path, status, severity, q)

        buf = io.StringIO()
        writer = csv.DictWriter(buf, fieldnames=["id", "title", "severity", "status", "created_at"])
        writer.writeheader()
        for r in rows:
            writer.writerow(
                {
                    "id": r["id"],
                    "title": _safe_csv_cell(r["title"]),
                    "severity": _safe_csv_cell(r["severity"]),
                    "status": _safe_csv_cell(r["status"]),
                    "created_at": _safe_csv_cell(r["created_at"]),
                }
            )
        csv_body = ("\ufeff" + buf.getvalue()) if bom else buf.getvalue()
        return Response(
            content=csv_body,
            media_type="text/csv; charset=utf-8",
            headers={"Content-Disposition": 'attachment; filename="qa_bugs.csv"'},
        )

    @app.get("/api/bugs/export.md")
    def export_bugs_markdown(
        status: Optional[Status] = Query(default=None),
        severity: Optional[Severity] = Query(default=None),
        q: Optional[str] = Query(default=None, max_length=120),
    ):
        rows = _query_filtered_bugs(db_path, status, severity, q)

        lines = [
            "# QA Bug & Triage Report",
            "",
            "| ID | Severity | Status | Title | Created (UTC) |",
            "| ---: | :--- | :--- | :--- | :--- |",
        ]
        for r in rows:
            lines.append(
                f"| {_md_cell(r['id'])} | {_md_cell(r['severity'])} | {_md_cell(r['status'])} | {_md_cell(r['title'])} | {_md_cell(r['created_at'])} |"
            )
        return Response(
            content="\n".join(lines) + "\n",
            media_type="text/markdown; charset=utf-8",
            headers={"Content-Disposition": 'attachment; filename="qa_bugs.md"'},
        )

    @app.get("/api/bugs/export.sarif")
    def export_bugs_sarif(
        status: Optional[Status] = Query(default=None),
        severity: Optional[Severity] = Query(default=None),
        q: Optional[str] = Query(default=None, max_length=120),
    ):
        rows = _query_filtered_bugs(db_path, status, severity, q)

        sev_to_level = {"critical": "error", "high": "error", "medium": "warning", "low": "note"}
        results = []
        for r in rows:
            sev = str(r["severity"]).lower()
            title_safe = _redact_public_ips(str(r["title"]))
            results.append(
                {
                    "ruleId": f"qa_bug_{sev}",
                    "level": sev_to_level.get(sev, "warning"),
                    "message": {"text": f"[#{r['id']}] ({r['status']}) {title_safe}"},
                    "properties": {
                        "bug_id": int(r["id"]),
                        "severity": sev,
                        "status": str(r["status"]),
                        "created_at": str(r["created_at"]),
                    },
                }
            )
        sarif = {
            "$schema": "https://json.schemastore.org/sarif-2.1.0.json",
            "version": "2.1.0",
            "runs": [{"tool": {"driver": {"name": "QA Bug Tracker API", "version": "1.1.0"}}, "results": results}],
        }
        return JSONResponse(
            content=sarif,
            media_type="application/sarif+json; charset=utf-8",
            headers={"Content-Disposition": 'attachment; filename="qa_bugs.sarif.json"'},
        )

    @app.get("/api/bugs/export.json")
    def export_bugs_json(
        status: Optional[Status] = Query(default=None),
        severity: Optional[Severity] = Query(default=None),
        q: Optional[str] = Query(default=None, max_length=120),
    ):
        rows = _query_filtered_bugs(db_path, status, severity, q)
        by_severity = {"low": 0, "medium": 0, "high": 0, "critical": 0}
        open_cnt = 0
        resolved_cnt = 0
        exported = []
        for r in rows:
            sev = str(r["severity"]).lower()
            st = str(r["status"]).lower()
            if sev in by_severity:
                by_severity[sev] += 1
            if st == "resolved":
                resolved_cnt += 1
            else:
                open_cnt += 1
            exported.append(
                {
                    "id": int(r["id"]),
                    "title": _redact_public_ips(str(r["title"] or "")),
                    "severity": sev,
                    "status": st,
                    "created_at": str(r["created_at"]),
                }
            )
        payload = {
            "summary": {
                "total": len(exported),
                "open": open_cnt,
                "resolved": resolved_cnt,
                "by_severity": by_severity,
            },
            "bugs": exported,
        }
        return JSONResponse(
            content=payload,
            media_type="application/json; charset=utf-8",
            headers={"Content-Disposition": 'attachment; filename="qa_bugs.json"'},
        )

    @app.get("/api/bugs")
    def list_bugs(
        status: Optional[Status] = Query(default=None),
        severity: Optional[Severity] = Query(default=None),
        q: Optional[str] = Query(default=None, max_length=120),
        limit: int = Query(default=100, ge=1, le=500),
        offset: int = Query(default=0, ge=0),
    ):
        conn = _connect(db_path)
        try:
            where_sql, params = _build_filter_sql(status, severity, q)
            sql = (
                "SELECT id, title, severity, status, created_at FROM bugs "
                f"{where_sql} ORDER BY id ASC LIMIT ? OFFSET ?"
            )
            params.extend([limit, offset])
            rows = conn.execute(sql, tuple(params)).fetchall()
            out = []
            for r in rows:
                d = dict(r)
                d["title"] = _redact_public_ips(str(d.get("title") or ""))
                out.append(d)
            return out
        finally:
            conn.close()

    @app.get("/api/bugs/{bug_id}")
    def get_bug(bug_id: int = ApiPath(..., ge=1)):
        conn = _connect(db_path)
        try:
            row = conn.execute(
                "SELECT id, title, severity, status, created_at FROM bugs WHERE id = ?",
                (bug_id,),
            ).fetchone()
            if row is None:
                raise HTTPException(status_code=404, detail="Bug not found")
            d = dict(row)
            d["title"] = _redact_public_ips(str(d.get("title") or ""))
            return d
        finally:
            conn.close()

    @app.post("/api/bugs", status_code=201)
    def create_bug(payload: BugCreate):
        clean_title = _redact_public_ips(html.unescape(payload.title)).strip()
        if not clean_title:
            raise HTTPException(status_code=422, detail="Title cannot be blank")
        conn = _connect(db_path)
        try:
            cur = conn.execute(
                "INSERT INTO bugs (title, severity, status) VALUES (?, ?, 'open')",
                (clean_title, payload.severity),
            )
            conn.commit()
            row = conn.execute(
                "SELECT id, title, severity, status, created_at FROM bugs WHERE id = ?",
                (cur.lastrowid,),
            ).fetchone()
            return dict(row)
        finally:
            conn.close()

    @app.patch("/api/bugs/{bug_id}")
    def update_bug(payload: BugUpdate, bug_id: int = ApiPath(..., ge=1)):
        updates: list[str] = []
        params: list[object] = []
        if payload.status is not None:
            updates.append("status = ?")
            params.append(payload.status)
        if payload.title is not None:
            clean_title = _redact_public_ips(html.unescape(payload.title)).strip()
            if not clean_title:
                raise HTTPException(status_code=422, detail="Title cannot be blank")
            updates.append("title = ?")
            params.append(clean_title)
        if payload.severity is not None:
            updates.append("severity = ?")
            params.append(payload.severity)
        params.append(bug_id)

        conn = _connect(db_path)
        try:
            cur = conn.execute(
                f"UPDATE bugs SET {', '.join(updates)} WHERE id = ?",
                tuple(params),
            )
            conn.commit()
            if cur.rowcount == 0:
                raise HTTPException(status_code=404, detail="Bug not found")
            row = conn.execute(
                "SELECT id, title, severity, status, created_at FROM bugs WHERE id = ?",
                (bug_id,),
            ).fetchone()
            return dict(row)
        finally:
            conn.close()

    @app.post("/api/bugs/bulk")
    def bulk_update_bugs(payload: BugBulkAction):
        clean_ids = list(dict.fromkeys(int(i) for i in payload.ids if int(i) > 0))
        if not clean_ids:
            raise HTTPException(status_code=422, detail="At least one positive bug ID is required")
        placeholders = ",".join("?" for _ in clean_ids)
        conn = _connect(db_path)
        try:
            if payload.action == "delete":
                cur = conn.execute(f"DELETE FROM bugs WHERE id IN ({placeholders})", tuple(clean_ids))
            else:
                new_status = "resolved" if payload.action == "resolve" else "open"
                cur = conn.execute(
                    f"UPDATE bugs SET status = ? WHERE id IN ({placeholders})",
                    (new_status, *clean_ids),
                )
            conn.commit()
            return {"action": payload.action, "affected": int(cur.rowcount)}
        finally:
            conn.close()

    @app.post("/api/import/junit")
    def import_junit_bugs(payload: JUnitImportRequest):
        try:
            items = parse_junit_failures(payload.xml)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=_redact_public_ips(str(exc)))
        if not items:
            return {"imported": 0, "skipped_duplicates": 0, "bugs": []}
        conn = _connect(db_path)
        try:
            existing_open = {
                str(r["title"])
                for r in conn.execute("SELECT title FROM bugs WHERE status = 'open'").fetchall()
            }
            created_bugs = []
            skipped = 0
            for item in items:
                if item["title"] in existing_open:
                    skipped += 1
                    continue
                cur = conn.execute(
                    "INSERT INTO bugs (title, severity, status) VALUES (?, ?, 'open')",
                    (item["title"], item["severity"]),
                )
                row = conn.execute(
                    "SELECT id, title, severity, status, created_at FROM bugs WHERE id = ?",
                    (cur.lastrowid,),
                ).fetchone()
                if row:
                    created_bugs.append(dict(row))
                    existing_open.add(item["title"])
            conn.commit()
            return {"imported": len(created_bugs), "skipped_duplicates": skipped, "bugs": created_bugs}
        finally:
            conn.close()

    @app.delete("/api/bugs/{bug_id}")
    def delete_bug(bug_id: int = ApiPath(..., ge=1)):
        conn = _connect(db_path)
        try:
            cur = conn.execute("DELETE FROM bugs WHERE id = ?", (bug_id,))
            conn.commit()
            if cur.rowcount == 0:
                raise HTTPException(status_code=404, detail="Bug not found")
            return {"deleted": bug_id}
        finally:
            conn.close()

    return app
