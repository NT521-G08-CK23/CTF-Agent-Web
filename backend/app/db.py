"""SQLite storage (stdlib only). Schema is a proposal: align it with member 1.

`state` is the run lifecycle; `verification` is the backend's own flag check
(matched | wrong_flag | no_flag | checker_error); `eval_status`/`success` and
the JSON `record` come from dataset_evaluation.normalize_baseline_log.
No flag value is ever stored.
"""
from __future__ import annotations

import json
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterator

SCHEMA_VERSION = 2
ACTIVE_STATES = ("queued", "preparing", "running", "cleaning")
FINAL_STATES = ("finished", "failed", "cancelled")


def utcnow() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


SCHEMA = """
CREATE TABLE IF NOT EXISTS batches (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    created_at TEXT NOT NULL,
    note       TEXT
);

CREATE TABLE IF NOT EXISTS runs (
    id               INTEGER PRIMARY KEY AUTOINCREMENT,
    batch_id         INTEGER REFERENCES batches(id),
    challenge_id     TEXT NOT NULL,
    category         TEXT,
    split            TEXT NOT NULL,
    model            TEXT NOT NULL,
    max_rounds       INTEGER NOT NULL,
    max_cost         REAL NOT NULL,
    label            TEXT,
    attempt          INTEGER NOT NULL DEFAULT 1,
    state            TEXT NOT NULL,   -- queued|preparing|running|cleaning|finished|failed|cancelled
    runtime_state    TEXT,            -- skipped|not_required|ready|failed|unavailable|cleaned|cleanup_failed
    runtime_resource TEXT,            -- compose project (ctf-eval-<id>-...), for manual cleanup
    created_at       TEXT NOT NULL,
    started_at       TEXT,
    finished_at      TEXT,
    exit_code        INTEGER,
    log_path         TEXT,
    error            TEXT,            -- redacted
    submissions      INTEGER NOT NULL DEFAULT 0,
    verification     TEXT,            -- matched|wrong_flag|no_flag|checker_error
    eval_status      TEXT,            -- from normalize_baseline_log
    success          INTEGER,         -- 1 / 0 / NULL
    record           TEXT             -- EvaluationRecord as JSON
);

CREATE INDEX IF NOT EXISTS idx_runs_state ON runs(state);
CREATE INDEX IF NOT EXISTS idx_runs_batch ON runs(batch_id);
"""

UPDATABLE = {
    "state", "runtime_state", "runtime_resource", "started_at", "finished_at",
    "exit_code", "log_path", "error", "submissions", "verification",
    "eval_status", "success", "record",
}


def _row(row: sqlite3.Row | None) -> dict | None:
    if row is None:
        return None
    out = dict(row)
    out["record"] = json.loads(out["record"]) if out["record"] else None
    return out


class Database:
    def __init__(self, path: Path | str):
        self.path = str(path)

    @contextmanager
    def _conn(self) -> Iterator[sqlite3.Connection]:
        conn = sqlite3.connect(self.path, timeout=30)
        conn.row_factory = sqlite3.Row
        try:
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

    def init(self) -> None:
        with self._conn() as c:
            c.execute("PRAGMA journal_mode=WAL")
            version = c.execute("PRAGMA user_version").fetchone()[0]
            exists = c.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='runs'").fetchone()
            if exists and version != SCHEMA_VERSION:
                # dev-only data from an older backend: keep it aside, start a fresh table
                c.execute("DROP TABLE IF EXISTS runs_old")
                c.execute("ALTER TABLE runs RENAME TO runs_old")
                c.execute("DROP INDEX IF EXISTS idx_runs_state")
                c.execute("DROP INDEX IF EXISTS idx_runs_batch")
            c.executescript(SCHEMA)
            c.execute(f"PRAGMA user_version = {SCHEMA_VERSION}")

    # ---- runs -------------------------------------------------------------
    def create_run(self, *, challenge_id: str, category: str | None, split: str, model: str,
                   max_rounds: int, max_cost: float, label: str | None = None,
                   attempt: int = 1, batch_id: int | None = None) -> dict:
        with self._conn() as c:
            cur = c.execute(
                "INSERT INTO runs (batch_id, challenge_id, category, split, model, max_rounds,"
                " max_cost, label, attempt, state, created_at)"
                " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 'queued', ?)",
                (batch_id, challenge_id, category, split, model, max_rounds, max_cost,
                 label, attempt, utcnow()))
            run_id = cur.lastrowid
        return self.get_run(run_id)  # type: ignore[return-value]

    def get_run(self, run_id: int) -> dict | None:
        with self._conn() as c:
            return _row(c.execute("SELECT * FROM runs WHERE id = ?", (run_id,)).fetchone())

    def next_attempt(self, challenge_id: str, model: str, label: str | None) -> int:
        with self._conn() as c:
            n = c.execute("SELECT COUNT(*) FROM runs WHERE challenge_id = ? AND model = ?"
                          " AND label IS ?", (challenge_id, model, label)).fetchone()[0]
        return n + 1

    def list_runs(self, *, state=None, challenge_id=None, batch_id=None,
                  limit: int = 50, offset: int = 0) -> tuple[list[dict], int]:
        where, args = self._filters(state, challenge_id, batch_id)
        with self._conn() as c:
            total = c.execute(f"SELECT COUNT(*) FROM runs{where}", args).fetchone()[0]
            rows = c.execute(f"SELECT * FROM runs{where} ORDER BY id DESC LIMIT ? OFFSET ?",
                             (*args, limit, offset)).fetchall()
        return [_row(r) for r in rows], total  # type: ignore[misc]

    def all_runs(self, batch_id: int | None = None) -> list[dict]:
        where, args = self._filters(None, None, batch_id)
        with self._conn() as c:
            rows = c.execute(f"SELECT * FROM runs{where} ORDER BY id", args).fetchall()
        return [_row(r) for r in rows]  # type: ignore[misc]

    @staticmethod
    def _filters(state, challenge_id, batch_id) -> tuple[str, list[Any]]:
        clauses, args = [], []
        for column, value in (("state", state), ("challenge_id", challenge_id),
                              ("batch_id", batch_id)):
            if value is not None:
                clauses.append(f"{column} = ?")
                args.append(value)
        return (" WHERE " + " AND ".join(clauses)) if clauses else "", args

    def update_run(self, run_id: int, **fields: Any) -> None:
        unknown = set(fields) - UPDATABLE
        if unknown:
            raise ValueError(f"cannot update columns: {sorted(unknown)}")
        if "record" in fields and fields["record"] is not None:
            fields["record"] = json.dumps(fields["record"], ensure_ascii=False)
        if not fields:
            return
        sets = ", ".join(f"{k} = ?" for k in fields)
        with self._conn() as c:
            c.execute(f"UPDATE runs SET {sets} WHERE id = ?", (*fields.values(), run_id))

    def fail_interrupted(self) -> list[dict]:
        placeholders = ",".join("?" * len(ACTIVE_STATES))
        with self._conn() as c:
            rows = c.execute(f"SELECT * FROM runs WHERE state IN ({placeholders})",
                             ACTIVE_STATES).fetchall()
            c.execute(f"UPDATE runs SET state = 'failed', finished_at = ?,"
                      f" error = 'interrupted by backend restart' WHERE state IN ({placeholders})",
                      (utcnow(), *ACTIVE_STATES))
        return [_row(r) for r in rows]  # type: ignore[misc]

    # ---- batches ----------------------------------------------------------
    def create_batch(self, note: str | None = None) -> int:
        with self._conn() as c:
            return c.execute("INSERT INTO batches (created_at, note) VALUES (?, ?)",
                             (utcnow(), note)).lastrowid  # type: ignore[return-value]

    def get_batch(self, batch_id: int) -> dict | None:
        with self._conn() as c:
            row = c.execute("SELECT * FROM batches WHERE id = ?", (batch_id,)).fetchone()
        return dict(row) if row else None
