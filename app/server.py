"""Minimal FastAPI + SQLite (WAL) Bug & Triage Tracker for QA Playwright & API testing."""

from __future__ import annotations

import csv
import html
import io
import ipaddress
import json
import os
import re
import sqlite3
import stat
import tempfile
from urllib.parse import urlsplit
try:
    import defusedxml.ElementTree as ET  # type: ignore[import-not-found]
except ImportError:
    import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Literal, Optional, Union

from fastapi import FastAPI, HTTPException, Path as ApiPath, Query, Request
from fastapi.responses import HTMLResponse, JSONResponse, PlainTextResponse, Response
from pydantic import BaseModel, Field, field_validator, model_validator

Severity = Literal["low", "medium", "high", "critical"]
Status = Literal["open", "resolved"]

_PKG_TEMPLATES = Path(__file__).resolve().parent / "templates"
_TEMPLATES_DIR = _PKG_TEMPLATES if _PKG_TEMPLATES.is_dir() else (Path(__file__).resolve().parent.parent / "templates")
_MAX_TEMPLATE_BYTES = 2 * 1024 * 1024
_IPV4_RE = re.compile(r"(?<!\d)(?<!\d\.)(?:(?:25[0-5]|2[0-4]\d|1?\d?\d)\.){3}(?:25[0-5]|2[0-4]\d|1?\d?\d)(?!\d|\.\d)")
_BRACKETED_IPV6_RE = re.compile(r"\[([0-9A-Fa-f:.]{2,45})(?:%[A-Za-z0-9_.-]+)?\]")
_BARE_IPV6_RE = re.compile(r"(?<![A-Za-z0-9:.])((?:[0-9A-Fa-f]{0,4}:){2,7}[0-9A-Fa-f:.]{0,15})(?:%[A-Za-z0-9_.-]+)?(?![A-Za-z0-9:.])")
_URL_CRED_RE = re.compile(r"(?i)\b([a-z][a-z0-9+.-]{0,15}://)([^/\s:@?#]+(?::[^/\s@?#]*)?@)")
_NONNUMERIC_PORT_USERINFO_RE = re.compile(
    r"(nonnumeric port:\s*'?)((?!\[REDACTED\b)[^/'\"@\s]+@)",
    re.IGNORECASE,
)
_BEARER_RE = re.compile(
    r"(?i)("
    r"\b(?:proxy-)?authorization[\"']?\s*:\s*[\"']?(?:(?:bearer|basic|token|apikey|api-key)\s+)?"
    r"|\b(?:x-goog-api-key|x-api-key|x-auth-token|x-csrf-token|x-xsrf-token|api-key)[\"']?\s*:\s*[\"']?"
    r"|(?<!-)\bbearer\s+"
    r"|(?<=-)\bbearer\s+(?=(?-i:[A-Za-z0-9._\-~+/=]*(?:[\d_~+/=]|[a-z][A-Z]|[A-Z]{2,}[a-z0-9])|[A-Za-z0-9]{12,}))"
    r"|(?<!-)\b(?:basic|token|apikey|api-key)\s+(?=(?-i:[A-Za-z0-9._\-~+/=]*(?:[\d_~+/=]|[a-z][A-Z]|[A-Z]{2,}[a-z0-9])|[A-Za-z0-9]{12,}))"
    r")(?!\[REDACTED\b|(?:bearer|basic|token|apikey|api-key)\s+\[REDACTED\b)([^\s,;'\}\]\")]+)"
)
_SECRET_KV_KEY_ALT = (
    r"(?:x-api-key|x-goog-api-key|x[_-]auth[_-]token|x[_-]csrf[_-]token|x?[_-]?csrftoken|"
    r"x?[_-]?xsrf[_-]?token|apikey|api[_-]?key|access[_-]?token|refresh[_-]?token|"
    r"auth[_-]?token|session[_-]?token|id[_-]?token|csrf[_-]?token|client[_-]?secret|"
    r"private[_-]?key|proxy[_-]?pass(?:word)?|smtp[_-]?pass(?:word)?|db[_-]?pass(?:word)?|"
    r"token|secret(?:[_-]?key)?|password|passwd|pwd|auth)"
)
_SECRET_KV_RE = re.compile(
    r"(?i)((?:^|(?<=[\s(\[{,;\"'=]))--?" + _SECRET_KV_KEY_ALT
    + r"(?:[\"']?\s*[:=]\s*[\"']?|\s+(?![\"']?\[REDACTED\b))"
    r"|(?<![A-Za-z0-9_-])" + _SECRET_KV_KEY_ALT + r"[\"']?\s*[:=]\s*[\"']?"
    r"|(?<=-)(?<!\bnon-)\b" + _SECRET_KV_KEY_ALT
    + r"[\"']?\s*[:=]\s*[\"']?(?=(?-i:[^\s\"'&,;\}\])]*(?:[\d_~+/=]|[a-z][A-Z]|[A-Z]{2,}[a-z0-9])|[A-Za-z0-9]{12,})))"
    r"(?!\[REDACTED\b|(?:bearer|basic|token|apikey|api-key)\s+\[REDACTED\b)([^\s,;\"'&}\])]+)"
)
_TOKEN_RE = re.compile(
    r"\b(?:sk-(?:ant-|proj-|live-|test-)?[A-Za-z0-9_-]{12,}"
    r"|gsk_[A-Za-z0-9_-]{12,}"
    r"|pplx-[A-Za-z0-9_-]{12,}"
    r"|nvapi-[A-Za-z0-9_-]{12,}"
    r"|csk-[A-Za-z0-9_-]{12,}"
    r"|AQ\.[A-Za-z0-9_-]{12,}"
    r"|SG\.(?:[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{4,}|[A-Za-z0-9_-]{12,}(?:\.[A-Za-z0-9_-]+)?)"
    r"|hf_[A-Za-z0-9_-]{12,}"
    r"|github_pat_[A-Za-z0-9_]{12,}"
    r"|gh[pousr]_[A-Za-z0-9_-]{12,}"
    r"|xox[baprs]-[A-Za-z0-9-]{10,}"
    r"|AIza[0-9A-Za-z_-]{16,}"
    r"|AKIA[0-9A-Z]{16})\b"
)
_WIN_USER_PATH_RE = re.compile(
    r"([A-Za-z]:[\\/]+Users[\\/]+)(?!(?:Public|Default(?:\s+User)?|All Users|<USER>|\[REDACTED-USER\])(?:[\\/;>\"'\}\]\),\s]|$))([^\\/:*?\"<>|\r\n';\}\]\),\s]+)",
    re.IGNORECASE,
)
_LINUX_HOME_PATH_RE = re.compile(
    r"(/home/)(?!(?:<USER>|linuxbrew|\[REDACTED-USER\])(?:[/;>\"'\}\]\),\s]|$))([^/\s\\:*?\"<>|\r\n';\}\]\),]+)"
)
_LOCAL_IPV4_NETS = (
    ipaddress.ip_network("10.0.0.0/8"),
    ipaddress.ip_network("172.16.0.0/12"),
    ipaddress.ip_network("192.168.0.0/16"),
    ipaddress.ip_network("127.0.0.0/8"),
    ipaddress.ip_network("169.254.0.0/16"),
    ipaddress.ip_network("0.0.0.0/8"),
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
    if not isinstance(text, str):
        if text is None:
            return ""
        text = str(text)
    if not text:
        return ""
    cleaned = _URL_CRED_RE.sub(r"\1[REDACTED-SECRET]@", text)
    cleaned = _NONNUMERIC_PORT_USERINFO_RE.sub(r"\1[REDACTED-SECRET]@", cleaned)
    cleaned = _BEARER_RE.sub(r"\1[REDACTED-SECRET]", cleaned)
    cleaned = _SECRET_KV_RE.sub(r"\1[REDACTED-SECRET]", cleaned)
    cleaned = _TOKEN_RE.sub("[REDACTED-SECRET]", cleaned)
    cleaned = _WIN_USER_PATH_RE.sub(r"\1[REDACTED-USER]", cleaned)
    cleaned = _LINUX_HOME_PATH_RE.sub(r"\1[REDACTED-USER]", cleaned)

    def _sub_v6(match: re.Match[str]) -> str:
        raw_ip = match.group(1).split("%", 1)[0]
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
    if not isinstance(value, str):
        raise ValueError("Title must be a string")
    if "\x00" in value:
        raise ValueError("Title cannot contain NUL bytes")
    cleaned = _CTRL_CHARS_RE.sub(" ", value).strip()
    if not cleaned or not html.unescape(cleaned).strip():
        raise ValueError("Title cannot be blank")
    return cleaned


def _sanitize_and_redact_title(value: object) -> str:
    """Redact IPs/secrets BEFORE enforcing the 120-char bug title limit cleanly without HTML mutation."""
    if not isinstance(value, str):
        raise ValueError("Title must be a string")
    if "\x00" in value:
        raise ValueError("Title cannot contain NUL bytes")
    raw_cleaned = _CTRL_CHARS_RE.sub(" ", value).strip()
    if not raw_cleaned or not html.unescape(raw_cleaned).strip():
        raise ValueError("Title cannot be blank")
    redacted = _CTRL_CHARS_RE.sub(" ", _redact_public_ips(raw_cleaned)).strip()
    if not redacted or not html.unescape(redacted).strip():
        raise ValueError("Title cannot be blank")
    if len(redacted) > 120:
        if len(raw_cleaned) <= 120:
            redacted = _safe_truncate_redacted(redacted, 120)
        else:
            raise ValueError("Title should have at most 120 characters after redaction")
    return redacted


class BugCreate(BaseModel):
    title: str = Field(..., min_length=1, max_length=4096)
    severity: Severity = "medium"

    @field_validator("title")
    @classmethod
    def strip_and_require_non_empty(cls, value: str) -> str:
        return _sanitize_and_redact_title(value)


class BugUpdate(BaseModel):
    status: Optional[Status] = None
    title: Optional[str] = Field(default=None, min_length=1, max_length=4096)
    severity: Optional[Severity] = None

    @field_validator("title")
    @classmethod
    def strip_optional_title(cls, value: Optional[str]) -> Optional[str]:
        if value is None:
            return None
        return _sanitize_and_redact_title(value)

    @model_validator(mode="after")
    def require_any_field(self) -> "BugUpdate":
        if self.status is None and self.title is None and self.severity is None:
            raise ValueError("At least one field (status, title, severity) must be provided")
        return self


class BugBulkAction(BaseModel):
    action: Literal["resolve", "reopen", "delete"]
    ids: list[int] = Field(..., min_length=1, max_length=200)

    @field_validator("ids", mode="before")
    @classmethod
    def reject_boolean_ids(cls, value: object) -> object:
        if isinstance(value, (list, tuple)) and any(
            isinstance(item, bool) or (isinstance(item, int) and item <= 0) for item in value
        ):
            raise ValueError("Bug IDs must be positive integers, not booleans or <= 0")
        return value

    @field_validator("ids", mode="after")
    @classmethod
    def require_positive_ids(cls, value: list[int]) -> list[int]:
        if any(item <= 0 for item in value):
            raise ValueError("Bug IDs must be positive integers > 0")
        return value


class JUnitImportRequest(BaseModel):
    xml: str = Field(..., min_length=1, max_length=1_000_000)


_XXE_DECL_RE = re.compile(r"<!\s*(?:DOCTYPE|ENTITY|ELEMENT|ATTLIST|NOTATION)\b", re.IGNORECASE)
_MAX_JUNIT_FAILURES = 500
_MAX_JUNIT_TESTCASES = 5000
_DANGEROUS_REPARSE_TAGS = {0xA000000C, 0xA0000003}


def has_control_chars(value: str) -> bool:
    """Return True if *value* contains ASCII control characters (0x00-0x1f or 0x7f)."""
    return any(ord(ch) < 32 or ord(ch) == 127 for ch in value)


def _coerce_safe_path_str(path: object) -> Optional[str]:
    """Return validated filesystem path string or None on invalid/blank/control input."""
    try:
        raw = os.fspath(path)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return None
    if not isinstance(raw, str) or not raw.strip() or has_control_chars(raw):
        return None
    return raw


def is_symlink_or_reparse(path: object) -> bool:
    """Return True if *path* is invalid, unreadable, or a symlink/NTFS junction/mount (fail-closed)."""
    raw = _coerce_safe_path_str(path)
    if raw is None:
        return True
    try:
        if os.path.islink(raw):
            return True
        st = os.lstat(raw)
    except FileNotFoundError:
        return False
    except OSError:
        return True
    if stat.S_ISLNK(getattr(st, "st_mode", 0)):
        return True
    attrs = getattr(st, "st_file_attributes", 0)
    if attrs & 0x400:
        tag = getattr(st, "st_reparse_tag", 0)
        return tag == 0 or tag in _DANGEROUS_REPARSE_TAGS
    return False


def has_symlink_or_reparse_ancestor(path: object) -> bool:
    """Return True if *path* or any non-root ancestor directory is invalid, unreadable, or a symlink/reparse point."""
    raw = _coerce_safe_path_str(path)
    if raw is None:
        return True
    try:
        candidate = Path(os.path.abspath(raw))
    except (OSError, ValueError):
        return True
    for check_path in (candidate, *candidate.parents):
        if check_path.parent == check_path:
            continue
        if is_symlink_or_reparse(check_path):
            return True
    return False


def read_safe_text_file(
    path: Union[str, Path],
    *,
    max_bytes: int = _MAX_TEMPLATE_BYTES,
    encoding: str = "utf-8",
    label: str = "file",
) -> str:
    """Safely read a regular local text file enforcing fail-closed lstat/fstat (dev, ino) TOCTOU and byte guards."""
    if isinstance(max_bytes, bool) or not isinstance(max_bytes, int) or max_bytes <= 0:
        raise ValueError("max_bytes must be a positive integer")
    raw = _coerce_safe_path_str(path)
    if raw is None:
        raise ValueError(f"Invalid {label} path (empty, non-path, or contains control characters)")
    candidate = Path(raw)
    if is_symlink_or_reparse(candidate) or has_symlink_or_reparse_ancestor(candidate):
        raise ValueError(f"Unsafe symlink/reparse {label} refused: {candidate}")
    try:
        st_lstat = os.lstat(candidate)
        st_pre = candidate.stat()
    except (FileNotFoundError, NotADirectoryError) as exc:
        raise ValueError(f"{label} not found: {candidate}") from exc
    except OSError as exc:
        raise ValueError(f"Cannot inspect {label}: {_redact_public_ips(str(exc))}") from exc
    if not stat.S_ISREG(getattr(st_lstat, "st_mode", 0)) or not stat.S_ISREG(getattr(st_pre, "st_mode", 0)):
        raise ValueError(f"{label} is not a regular file: {candidate}")
    if getattr(st_lstat, "st_size", 0) > max_bytes or getattr(st_pre, "st_size", 0) > max_bytes:
        raise ValueError(f"{label} exceeds {max_bytes} byte limit: {candidate}")
    if is_symlink_or_reparse(candidate) or has_symlink_or_reparse_ancestor(candidate):
        raise ValueError(f"Unsafe symlink/reparse {label} refused: {candidate}")
    try:
        with open(candidate, "rb") as fh:
            st_fd = os.fstat(fh.fileno())
            if not stat.S_ISREG(getattr(st_fd, "st_mode", 0)):
                raise ValueError(f"{label} is not a regular file: {candidate}")
            fd_size = getattr(st_fd, "st_size", None)
            if fd_size is not None and fd_size > max_bytes:
                raise ValueError(f"{label} exceeds {max_bytes} byte limit: {candidate}")
            l_dev = getattr(st_lstat, "st_dev", None)
            l_ino = getattr(st_lstat, "st_ino", None)
            f_dev = getattr(st_fd, "st_dev", None)
            f_ino = getattr(st_fd, "st_ino", None)
            if (
                l_dev is not None
                and l_ino is not None
                and f_dev is not None
                and f_ino is not None
                and (l_dev or l_ino or f_dev or f_ino)
                and (f_dev, f_ino) != (l_dev, l_ino)
            ):
                raise ValueError(f"{label} changed during read (TOCTOU mismatch): {candidate}")
            data = fh.read(max_bytes + 1)
    except OSError as exc:
        raise ValueError(f"Unable to read {label}: {_redact_public_ips(str(exc))}") from exc
    if len(data) > max_bytes:
        raise ValueError(f"{label} exceeds {max_bytes} byte limit: {candidate}")
    try:
        return data.decode(encoding)
    except UnicodeDecodeError as exc:
        raise ValueError(f"{label} is not valid {encoding}: {candidate}") from exc


def atomic_write_text(path: Union[str, Path], content: str, encoding: str = "utf-8") -> Path:
    """Write text atomically while rejecting control characters and symlink/reparse targets."""
    raw = str(path)
    if not raw.strip() or has_control_chars(raw):
        raise ValueError("Invalid output path (empty or contains control characters)")
    target = Path(path)
    if is_symlink_or_reparse(target.parent) or has_symlink_or_reparse_ancestor(target):
        raise ValueError(f"Unsafe symlink/reparse parent directory refused: {target.parent}")
    target.parent.mkdir(parents=True, exist_ok=True)
    if is_symlink_or_reparse(target.parent) or has_symlink_or_reparse_ancestor(target.parent):
        raise ValueError(f"Unsafe symlink/reparse parent directory refused: {target.parent}")
    if is_symlink_or_reparse(target):
        raise ValueError(f"Unsafe symlink/reparse target refused: {target}")

    fd, tmp_name = tempfile.mkstemp(prefix=".qa_", suffix=".tmp", dir=str(target.parent))
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, "w", encoding=encoding, newline="\n") as fh:
            fh.write(content)
            fh.flush()
            os.fsync(fh.fileno())
        if is_symlink_or_reparse(target) or has_symlink_or_reparse_ancestor(target):
            raise ValueError(f"Unsafe symlink/reparse target refused: {target}")
        os.replace(tmp_path, target)
    except BaseException:
        try:
            if tmp_path.exists():
                tmp_path.unlink()
        except OSError:
            pass
        raise
    return target


def _safe_truncate_redacted(text: str, limit: int = 120) -> str:
    """Truncate text without bisecting an active [REDACTED-*] placeholder tag or prefix."""
    if len(text) <= limit:
        return text
    cut = text[:limit]
    last_open = cut.rfind("[")
    if last_open != -1 and "]" not in cut[last_open:]:
        tail = cut[last_open:]
        if "[REDACTED".startswith(tail) or tail.startswith("[REDACTED"):
            cut = cut[:last_open].rstrip()
    return cut


def _xml_local_tag(elem: object) -> str:
    """Return lowercase XML local element name stripped of any namespace prefix."""
    tag = getattr(elem, "tag", "")
    if not isinstance(tag, str):
        return ""
    return tag.split("}", 1)[-1].lower()


def parse_junit_failures(xml_text: str) -> list[dict[str, str]]:
    """Safely parse JUnit XML failures/errors while blocking DOCTYPE/ENTITY XXE declarations."""
    if not isinstance(xml_text, str):
        raise ValueError("JUnit XML payload must be a string")
    if "\x00" in xml_text:
        raise ValueError("Malformed JUnit XML: NUL byte rejected")
    raw = xml_text.lstrip("\ufeff").strip()
    if not raw:
        raise ValueError("JUnit XML payload must not be empty")
    if len(raw.encode("utf-8")) > 1_000_000:
        raise ValueError("JUnit XML payload exceeds 1,000,000 byte limit")
    if _XXE_DECL_RE.search(raw):
        raise ValueError("DOCTYPE and ENTITY declarations are rejected (XXE guard)")
    try:
        root = ET.fromstring(raw)
    except ET.ParseError as exc:
        raise ValueError(f"Malformed JUnit XML: {_redact_public_ips(str(exc))}") from exc

    root_tag = _xml_local_tag(root)
    if root_tag not in {"testsuite", "testsuites"}:
        raise ValueError(f"Unsupported JUnit root element <{root_tag}>; expected <testsuite> or <testsuites>")

    extracted: list[dict[str, str]] = []
    seen_tc = 0
    for tc in root.iter():
        if _xml_local_tag(tc) != "testcase":
            continue
        seen_tc += 1
        if seen_tc > _MAX_JUNIT_TESTCASES:
            raise ValueError(f"JUnit XML exceeds maximum testcase limit ({_MAX_JUNIT_TESTCASES})")
        tc_name = (tc.attrib.get("name") or "").strip() or "unnamed_test"
        cls_name = (tc.attrib.get("classname") or "").strip()
        prefix = f"{cls_name.split('.')[-1]}::{tc_name}" if cls_name else tc_name
        err_el = next((ch for ch in tc if _xml_local_tag(ch) == "error"), None)
        fail_el = next((ch for ch in tc if _xml_local_tag(ch) == "failure"), None)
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
        safe_title = _safe_truncate_redacted(_redact_public_ips(normalized), 120)
        extracted.append({"title": safe_title, "severity": sev})
    return extracted


def _connect(db_path: Path) -> sqlite3.Connection:
    if (
        is_symlink_or_reparse(db_path)
        or is_symlink_or_reparse(db_path.parent)
        or has_symlink_or_reparse_ancestor(db_path)
    ):
        raise ValueError(f"Unsafe symlink/reparse database path refused: {_redact_public_ips(str(db_path))}")
    conn = sqlite3.connect(str(db_path), timeout=5.0, check_same_thread=False)
    try:
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA busy_timeout=5000;")
        return conn
    except BaseException:
        conn.close()
        raise


def _safe_csv_cell(value: object) -> str:
    """Neutralize spreadsheet formula-injection prefixes, normalize CRLF/CR, and redact public IPs/secrets."""
    text = _redact_public_ips(str(value if value is not None else "")).replace("\r\n", "\n").replace("\r", "\n")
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
    if q is not None and "\x00" in q:
        raise HTTPException(status_code=400, detail="Search query cannot contain NUL bytes")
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
    raw_db = str(db_path)
    if not raw_db.strip() or has_control_chars(raw_db):
        raise ValueError("Invalid database path (empty or contains control characters)")
    candidate = Path(db_path)
    if (
        is_symlink_or_reparse(candidate)
        or is_symlink_or_reparse(candidate.parent)
        or has_symlink_or_reparse_ancestor(candidate)
    ):
        raise ValueError(f"Unsafe symlink/reparse database path refused: {candidate}")
    candidate.parent.mkdir(parents=True, exist_ok=True)
    if (
        is_symlink_or_reparse(candidate)
        or is_symlink_or_reparse(candidate.parent)
        or has_symlink_or_reparse_ancestor(candidate)
    ):
        raise ValueError(f"Unsafe symlink/reparse database path refused: {candidate}")
    conn = _connect(candidate)
    try:
        conn.execute("PRAGMA journal_mode=WAL;")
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


def _is_loopback_host(host: str) -> bool:
    clean = host.strip().strip("[]").split("%", 1)[0].lower().rstrip(".")
    if clean == "localhost":
        return True
    try:
        return ipaddress.ip_address(clean).is_loopback
    except ValueError:
        return False


def _is_trusted_loopback_host_header(raw_host: str) -> bool:
    if not raw_host or any(ord(ch) < 32 or ord(ch) == 127 or ch.isspace() for ch in raw_host):
        return False
    try:
        parsed = urlsplit(f"http://{raw_host}")
        port = parsed.port
    except ValueError:
        return False
    if port is not None and not (1 <= port <= 65535):
        return False
    if parsed.username or parsed.password or parsed.path or parsed.query or parsed.fragment:
        return False
    hostname = (parsed.hostname or "").strip().lower().rstrip(".")
    if not hostname:
        return False
    return _is_loopback_host(hostname)


def create_app(
    db_path: Path = Path("local_bugs.sqlite"),
    bind_host: str = "127.0.0.1",
) -> FastAPI:
    init_db(db_path)
    loopback_only = _is_loopback_host(bind_host)
    app = FastAPI(title="QA Bug Tracker API", version="1.1.0")

    @app.exception_handler(ValueError)
    async def handle_value_error(_request: Request, exc: ValueError):
        return JSONResponse({"detail": _redact_public_ips(str(exc))}, status_code=500)

    @app.middleware("http")
    async def add_security_headers(request: Request, call_next):
        if loopback_only and not (request.client and request.client.host == "testclient"):
            host_vals = request.headers.getlist("host")
            if len(host_vals) != 1 or not _is_trusted_loopback_host_header(host_vals[0].strip()):
                return PlainTextResponse("Untrusted Host header", status_code=403)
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
        try:
            content = read_safe_text_file(
                template_path,
                max_bytes=_MAX_TEMPLATE_BYTES,
                encoding="utf-8",
                label="UI template",
            )
        except ValueError as exc:
            detail = (
                "Unsafe UI template swap detected (TOCTOU mismatch)"
                if "TOCTOU mismatch" in str(exc)
                else "Unable to read UI template"
            )
            raise HTTPException(status_code=500, detail=detail) from exc
        return HTMLResponse(content=content)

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
        rules = []
        seen_rules: set[str] = set()
        results = []
        for r in rows:
            sev = str(r["severity"]).lower()
            level = sev_to_level.get(sev, "warning")
            rule_id = f"qa_bug_{sev}"
            if rule_id not in seen_rules:
                seen_rules.add(rule_id)
                rules.append(
                    {
                        "id": rule_id,
                        "name": f"QA Bug ({sev.upper()})",
                        "shortDescription": {"text": f"Tracked {sev} severity QA issue"},
                        "fullDescription": {"text": f"Tracked {sev} severity QA issue in QA Bug Tracker API."},
                        "defaultConfiguration": {"level": level},
                    }
                )
            title_safe = re.sub(r"[\r\n]+", " ", _redact_public_ips(str(r["title"])))
            results.append(
                {
                    "ruleId": rule_id,
                    "level": level,
                    "message": {"text": f"[#{r['id']}] ({r['status']}) {title_safe}"},
                    "locations": [
                        {
                            "physicalLocation": {
                                "artifactLocation": {"uri": "qa-tracker/bugs"},
                            }
                        }
                    ],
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
            "runs": [{"tool": {"driver": {"name": "QA Bug Tracker API", "version": "1.1.0", "rules": rules}}, "results": results}],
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
        try:
            clean_title = _sanitize_and_redact_title(payload.title)
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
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
            try:
                clean_title = _sanitize_and_redact_title(payload.title)
            except ValueError as exc:
                raise HTTPException(status_code=422, detail=str(exc)) from exc
            updates.append("title = ?")
            params.append(clean_title)
        if payload.severity is not None:
            updates.append("severity = ?")
            params.append(payload.severity)
        if not updates:
            raise HTTPException(
                status_code=422,
                detail="At least one field (title, severity, or status) must be provided",
            )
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
