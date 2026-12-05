"""Minimal FastAPI + SQLite (WAL) Bug & Triage Tracker for QA Playwright & API testing."""

import html
import sqlite3
from pathlib import Path
from typing import Literal, Optional

from fastapi import FastAPI, HTTPException, Query
from fastapi.responses import HTMLResponse
from pydantic import BaseModel, Field, field_validator

Severity = Literal["low", "medium", "high", "critical"]
Status = Literal["open", "resolved"]


class BugCreate(BaseModel):
    title: str = Field(..., min_length=1, max_length=120)
    severity: Severity = "medium"

    @field_validator("title")
    @classmethod
    def strip_and_require_non_empty(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("Title cannot be blank")
        return cleaned


class BugUpdate(BaseModel):
    status: Status


def _connect(db_path: Path) -> sqlite3.Connection:
    conn = sqlite3.connect(str(db_path), timeout=5.0, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL;")
    conn.execute("PRAGMA busy_timeout=5000;")
    return conn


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


_HTML_PAGE = """<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>QA Bug Tracker</title>
  <style>
    *, *::before, *::after { box-sizing: border-box; }
    body { font-family: 'Segoe UI', sans-serif; background: #0f172a; color: #e2e8f0; margin: 0; padding: 32px; }
    .wrap { max-width: 760px; margin: 0 auto; background: #1e293b; border: 1px solid #334155; border-radius: 14px; padding: 24px; width: 100%; }
    h1 { margin: 0 0 16px; font-size: 24px; color: #f8fafc; }
    form { display: flex; gap: 10px; margin-bottom: 12px; }
    input, select, button { padding: 10px 12px; border-radius: 8px; border: 1px solid #475569; background: #0f172a; color: #f1f5f9; font-size: 14px; min-width: 0; }
    input { flex: 1; }
    button { background: #4f46e5; border-color: #4f46e5; cursor: pointer; font-weight: 600; }
    button:hover { background: #6366f1; }
    .controls { display: flex; justify-content: space-between; align-items: center; gap: 10px; margin: 14px 0; flex-wrap: wrap; }
    .filters { display: flex; gap: 8px; flex-wrap: wrap; }
    .filters button.active { background: #0ea5e9; border-color: #0ea5e9; color: #0f172a; }
    .search-box { flex: 1; min-width: 180px; }
    .error { color: #fca5a5; background: rgba(239, 68, 68, 0.12); border: 1px solid #ef4444; padding: 8px 12px; border-radius: 8px; margin-bottom: 12px; display: none; }
    ul { list-style: none; padding: 0; margin: 0; display: flex; flex-direction: column; gap: 10px; }
    li { display: flex; justify-content: space-between; align-items: center; gap: 12px; padding: 12px 14px; background: #0f172a; border: 1px solid #334155; border-radius: 10px; }
    .meta { display: flex; gap: 10px; align-items: center; flex-wrap: wrap; min-width: 0; }
    .bug-title { overflow-wrap: anywhere; }
    .badge { font-size: 12px; padding: 3px 8px; border-radius: 6px; background: #334155; text-transform: uppercase; }
    .badge.open { background: rgba(251, 191, 36, 0.2); color: #fbbf24; }
    .badge.resolved { background: rgba(52, 211, 153, 0.2); color: #34d399; }
    .actions { display: flex; gap: 8px; flex-shrink: 0; }
    .btn-sec { background: #334155; border-color: #475569; }
    .btn-del { background: #dc2626; border-color: #dc2626; }
    .empty { color: #94a3b8; font-style: italic; padding: 12px 0; }
    @media (max-width: 640px) {
      body { padding: 12px; }
      .wrap { padding: 16px; }
      form { flex-direction: column; }
      .controls { flex-direction: column; align-items: stretch; }
      .search-box { width: 100%; }
      li { flex-direction: column; align-items: flex-start; }
      .actions { width: 100%; justify-content: flex-end; }
    }
  </style>
</head>
<body>
  <div class="wrap">
    <h1>QA Bug &amp; Triage Tracker</h1>
    <div id="error-banner" class="error" role="alert"></div>
    <form id="bug-form" novalidate>
      <input id="bug-title" name="title" type="text" placeholder="Describe bug or test failure..." />
      <select id="bug-severity" name="severity">
        <option value="low">low</option>
        <option value="medium" selected>medium</option>
        <option value="high">high</option>
        <option value="critical">critical</option>
      </select>
      <button id="add-bug-btn" type="submit">Add Bug</button>
    </form>
    <div class="controls">
      <div class="filters">
        <button type="button" class="filter-btn active" data-filter="all">All</button>
        <button type="button" class="filter-btn" data-filter="open">Open</button>
        <button type="button" class="filter-btn" data-filter="resolved">Resolved</button>
      </div>
      <input id="bug-search" class="search-box" type="search" placeholder="Search bugs..." aria-label="Search bugs" />
    </div>
    <div id="empty-state" class="empty">No bugs logged yet.</div>
    <ul id="bug-list"></ul>
  </div>
  <script>
    let currentFilter = 'all';
    let currentQuery = '';
    let activeLoadController = null;

    function showError(msg) {
      const el = document.getElementById('error-banner');
      if (!msg) { el.style.display = 'none'; el.textContent = ''; return; }
      el.textContent = msg;
      el.style.display = 'block';
    }

    async function loadBugs() {
      if (activeLoadController) activeLoadController.abort();
      activeLoadController = new AbortController();
      const params = new URLSearchParams();
      if (currentFilter !== 'all') params.set('status', currentFilter);
      if (currentQuery) params.set('q', currentQuery);
      const qs = params.toString();
      let res;
      try {
        res = await fetch('/api/bugs' + (qs ? '?' + qs : ''), { signal: activeLoadController.signal });
      } catch (err) {
        if (err && err.name === 'AbortError') return;
        showError('Network error while loading bugs.');
        return;
      }
      if (!res.ok) {
        showError('Failed to load bugs (HTTP ' + res.status + ')');
        return;
      }
      const items = await res.json();
      const list = document.getElementById('bug-list');
      const empty = document.getElementById('empty-state');
      list.innerHTML = '';
      empty.style.display = items.length ? 'none' : 'block';
      for (const item of items) {
        const li = document.createElement('li');
        li.dataset.id = item.id;
        const meta = document.createElement('div');
        meta.className = 'meta';
        const titleSpan = document.createElement('span');
        titleSpan.className = 'bug-title';
        titleSpan.textContent = item.title;
        const sevSpan = document.createElement('span');
        sevSpan.className = 'badge';
        sevSpan.textContent = item.severity;
        const statusSpan = document.createElement('span');
        statusSpan.className = 'badge ' + item.status;
        statusSpan.textContent = item.status;
        meta.append(titleSpan, sevSpan, statusSpan);

        const actions = document.createElement('div');
        actions.className = 'actions';
        const toggleBtn = document.createElement('button');
        toggleBtn.type = 'button';
        toggleBtn.className = 'btn-sec toggle-btn';
        toggleBtn.textContent = item.status === 'open' ? 'Resolve' : 'Reopen';
        toggleBtn.onclick = async () => {
          const next = item.status === 'open' ? 'resolved' : 'open';
          const res = await fetch('/api/bugs/' + item.id, {
            method: 'PATCH',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ status: next })
          });
          if (!res.ok) {
            showError('Failed to update bug (HTTP ' + res.status + ')');
            return;
          }
          await loadBugs();
        };

        const delBtn = document.createElement('button');
        delBtn.type = 'button';
        delBtn.className = 'btn-del delete-btn';
        delBtn.textContent = 'Delete';
        delBtn.onclick = async () => {
          const res = await fetch('/api/bugs/' + item.id, { method: 'DELETE' });
          if (!res.ok) {
            showError('Failed to delete bug (HTTP ' + res.status + ')');
            return;
          }
          await loadBugs();
        };

        actions.append(toggleBtn, delBtn);
        li.append(meta, actions);
        list.appendChild(li);
      }
    }

    document.getElementById('bug-form').addEventListener('submit', async (e) => {
      e.preventDefault();
      showError('');
      const titleInput = document.getElementById('bug-title');
      const severityInput = document.getElementById('bug-severity');
      const title = titleInput.value.trim();
      if (!title) {
        showError('Bug title is required.');
        return;
      }
      const res = await fetch('/api/bugs', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ title, severity: severityInput.value })
      });
      if (!res.ok) {
        const err = await res.json();
        showError(err.detail ? JSON.stringify(err.detail) : 'Failed to create bug');
        return;
      }
      titleInput.value = '';
      await loadBugs();
    });

    document.querySelectorAll('.filter-btn').forEach(btn => {
      btn.addEventListener('click', async () => {
        document.querySelectorAll('.filter-btn').forEach(b => b.classList.remove('active'));
        btn.classList.add('active');
        currentFilter = btn.dataset.filter;
        await loadBugs();
      });
    });

    document.getElementById('bug-search').addEventListener('input', async (e) => {
      currentQuery = e.target.value.trim();
      await loadBugs();
    });

    loadBugs();
  </script>
</body>
</html>
"""


def create_app(db_path: Path) -> FastAPI:
    init_db(db_path)
    app = FastAPI(title="QA Bug Tracker API", version="1.0.0")

    @app.get("/health")
    def health():
        return {"status": "ok"}

    @app.get("/", response_class=HTMLResponse)
    def index():
        return HTMLResponse(content=_HTML_PAGE)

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
            clauses = []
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
            sql = (
                "SELECT id, title, severity, status, created_at FROM bugs "
                f"{where_sql} ORDER BY id ASC LIMIT ? OFFSET ?"
            )
            params.extend([limit, offset])
            rows = conn.execute(sql, tuple(params)).fetchall()
            return [dict(r) for r in rows]
        finally:
            conn.close()

    @app.post("/api/bugs", status_code=201)
    def create_bug(payload: BugCreate):
        clean_title = html.unescape(payload.title)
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
    def update_bug(bug_id: int, payload: BugUpdate):
        conn = _connect(db_path)
        try:
            cur = conn.execute(
                "UPDATE bugs SET status = ? WHERE id = ?",
                (payload.status, bug_id),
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

    @app.delete("/api/bugs/{bug_id}")
    def delete_bug(bug_id: int):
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
