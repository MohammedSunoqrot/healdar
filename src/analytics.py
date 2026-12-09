"""
Healdar analytics — lightweight SQLite usage tracking.

One row per query. Question text is NOT stored by default: questions can carry
commercially sensitive or personal detail, and the aggregate counts this panel
shows do not need it. Set HEALDAR_ANALYTICS_QUESTIONS=1 to opt in.

All timestamps are UTC, and "today" is evaluated in UTC too, so the daily count
cannot disagree with the rows it is counting.

Note on hosting: on an ephemeral filesystem (HuggingFace Spaces, Streamlit
Cloud) this database is wiped on every restart. Set HEALDAR_ANALYTICS_DATASET
and HEALDAR_HF_TOKEN to also keep each row in a private HuggingFace dataset,
which is what the usage page reads.
"""

from __future__ import annotations

import csv
import io
import json
import logging
import sqlite3
import threading
import uuid
from datetime import UTC, datetime
from pathlib import Path

import config

DB_PATH: Path = config.RUNTIME_DIR / "analytics.db"
log = logging.getLogger(__name__)

_DDL = """
CREATE TABLE IF NOT EXISTS queries (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    timestamp    TEXT    NOT NULL,   -- ISO-8601, UTC
    question     TEXT,               -- NULL unless opted in
    language     TEXT    NOT NULL,   -- 'en' | 'ar'
    mode         TEXT    NOT NULL,   -- 'single' | 'compare'
    jurisdiction TEXT,               -- single mode
    jx_left      TEXT,               -- compare mode
    jx_right     TEXT,               -- compare mode
    response_ms  INTEGER,            -- wall-clock ms for the query
    no_context   INTEGER DEFAULT 0   -- 1 if nothing relevant was found
);
CREATE INDEX IF NOT EXISTS idx_queries_timestamp ON queries(timestamp);
"""

_COLUMNS = [
    "id", "timestamp", "question", "language", "mode",
    "jurisdiction", "jx_left", "jx_right", "response_ms", "no_context",
]


def _utc_now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


def _utc_today() -> str:
    return datetime.now(UTC).date().isoformat()


def _connect() -> sqlite3.Connection:
    conn = sqlite3.connect(DB_PATH)
    conn.execute("PRAGMA journal_mode=WAL")   # safe across concurrent sessions
    return conn


# ---------------------------------------------------------------------------
# Init
# ---------------------------------------------------------------------------

def init_db() -> None:
    """Create the database and table if they do not exist yet."""
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    with _connect() as conn:
        conn.executescript(_DDL)


# ---------------------------------------------------------------------------
# Durable copy — private HuggingFace dataset
# ---------------------------------------------------------------------------

def remote_enabled() -> bool:
    return bool(config.ANALYTICS_DATASET and config.ANALYTICS_HF_TOKEN)


def _private_api():
    """An API client for the dataset, which is created private if missing.

    Refuses a public dataset: rows may carry question text.
    """
    from huggingface_hub import HfApi

    api = HfApi(token=config.ANALYTICS_HF_TOKEN)
    repo = config.ANALYTICS_DATASET
    api.create_repo(repo, repo_type="dataset", private=True, exist_ok=True)
    if not api.repo_info(repo, repo_type="dataset").private:
        raise RuntimeError(f"Dataset {repo} is public; make it private.")
    return api


def _upload(row: dict, folder: str = "queries", name: str | None = None) -> None:
    """Store one row as its own file, so concurrent writes never collide."""
    try:
        stamp = row["timestamp"]
        name = name or stamp[11:19].replace(":", "") + "-" + uuid.uuid4().hex[:8]
        _private_api().upload_file(
            path_or_fileobj=json.dumps(row, ensure_ascii=False).encode("utf-8"),
            path_in_repo=f"{folder}/{stamp[:10]}/{name}.json",
            repo_id=config.ANALYTICS_DATASET,
            repo_type="dataset",
            commit_message=f"log {folder}",
        )
    except Exception as exc:
        log.warning("Could not save usage record: %s", exc)


def _in_background(row: dict, folder: str = "queries", name: str | None = None) -> None:
    # The visitor's page must not wait for an upload.
    threading.Thread(target=_upload, args=(row, folder, name), daemon=True).start()


def load_remote_rows() -> list[dict]:
    """
    Every stored question, oldest first, each with its visitor rating under
    "feedback": 1 helpful, 0 not helpful, None unrated. Raises if the dataset
    cannot be read.
    """
    from huggingface_hub import snapshot_download

    _private_api()
    folder = snapshot_download(
        config.ANALYTICS_DATASET,
        repo_type="dataset",
        token=config.ANALYTICS_HF_TOKEN,
        allow_patterns=["queries/*", "feedback/*"],
    )

    def read(pattern: str) -> list[dict]:
        return [json.loads(f.read_text(encoding="utf-8")) for f in Path(folder).glob(pattern)]

    ratings = {f["query_id"]: f["score"] for f in read("feedback/*/*.json")}
    rows = read("queries/*/*.json")
    for row in rows:
        row["feedback"] = ratings.get(row.get("id"))
    return sorted(rows, key=lambda r: r["timestamp"])


# ---------------------------------------------------------------------------
# Write
# ---------------------------------------------------------------------------

def log_query(
    question:     str,
    language:     str,
    mode:         str,
    jurisdiction: str | None = None,
    jx_left:      str | None = None,
    jx_right:     str | None = None,
    response_ms:  int | None = None,
    no_context:   bool = False,
    attachment:   str | None = None,
) -> str:
    """
    Record one query and return its id, for attaching a rating later.
    Never raises — analytics must not break the app.
    """
    row = {
        "id":           uuid.uuid4().hex,
        "timestamp":    _utc_now(),
        "question":     question if config.ANALYTICS_STORE_QUESTIONS else None,
        "language":     language,
        "mode":         mode,
        "jurisdiction": jurisdiction,
        "jx_left":      jx_left,
        "jx_right":     jx_right,
        "response_ms":  response_ms,
        "no_context":   int(no_context),
        "attachment":   attachment,   # file type only, e.g. "pdf"
    }
    try:
        with _connect() as conn:
            conn.execute(
                """INSERT INTO queries
                   (timestamp, question, language, mode, jurisdiction,
                    jx_left, jx_right, response_ms, no_context)
                   VALUES (:timestamp, :question, :language, :mode, :jurisdiction,
                           :jx_left, :jx_right, :response_ms, :no_context)""",
                row,
            )
    except Exception:
        pass
    if remote_enabled():
        _in_background(row)
    return row["id"]


def log_feedback(query_id: str, score: int | None) -> None:
    """
    A visitor's rating of one answer: 1 helpful, 0 not helpful, None withdrawn.
    One file per question, so changing the vote replaces it.
    """
    if not (remote_enabled() and query_id):
        return
    _in_background({"query_id": query_id, "timestamp": _utc_now(), "score": score},
                   folder="feedback", name=query_id)


# ---------------------------------------------------------------------------
# Read — summary stats
# ---------------------------------------------------------------------------

def get_summary() -> dict:
    """Aggregated stats as a plain dict. Safe to call when the DB is missing."""
    try:
        with _connect() as conn:
            conn.row_factory = sqlite3.Row

            total = conn.execute("SELECT COUNT(*) FROM queries").fetchone()[0]
            if not total:
                return {"total": 0}

            today = conn.execute(
                "SELECT COUNT(*) FROM queries WHERE timestamp LIKE ?",
                (f"{_utc_today()}%",),
            ).fetchone()[0]

            lang_rows = conn.execute(
                "SELECT language, COUNT(*) n FROM queries "
                "GROUP BY language ORDER BY n DESC"
            ).fetchall()

            jx_rows = conn.execute(
                "SELECT jurisdiction, COUNT(*) n FROM queries "
                "WHERE jurisdiction IS NOT NULL AND mode='single' "
                "GROUP BY jurisdiction ORDER BY n DESC LIMIT 5"
            ).fetchall()

            compare_n = conn.execute(
                "SELECT COUNT(*) FROM queries WHERE mode='compare'"
            ).fetchone()[0]

            avg_ms = conn.execute(
                "SELECT AVG(response_ms) FROM queries WHERE response_ms IS NOT NULL"
            ).fetchone()[0]

            no_ctx_n = conn.execute(
                "SELECT COUNT(*) FROM queries WHERE no_context=1"
            ).fetchone()[0]

            return {
                "total":             total,
                "today":             today,
                "languages":         [dict(r) for r in lang_rows],
                "top_jurisdictions": [dict(r) for r in jx_rows],
                "compare_pct":       round(compare_n / total * 100),
                "avg_response_ms":   round(avg_ms) if avg_ms else None,
                "no_context_pct":    round(no_ctx_n / total * 100),
            }
    except Exception:
        return {"total": 0}


# ---------------------------------------------------------------------------
# Export
# ---------------------------------------------------------------------------

def export_csv() -> bytes:
    """All rows as UTF-8 CSV bytes. Returns a header-only file on failure."""
    buf = io.StringIO()
    writer = csv.DictWriter(buf, fieldnames=_COLUMNS)
    writer.writeheader()
    try:
        with _connect() as conn:
            conn.row_factory = sqlite3.Row
            rows = conn.execute(
                "SELECT * FROM queries ORDER BY timestamp DESC"
            ).fetchall()
        writer.writerows([{k: r[k] for k in _COLUMNS} for r in rows])
    except Exception:
        pass
    return buf.getvalue().encode("utf-8")
