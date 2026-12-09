"""SQLite dictionary lookup and translation/AI explanation cache for Lingua."""
from __future__ import annotations

import hashlib
import json
import os
import sqlite3
import sys
import threading
from contextlib import contextmanager
from pathlib import Path
from typing import Any


def get_app_root() -> Path:
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent.parent


ROOT = get_app_root()
DATA_DIR = ROOT / "data"
DICT_DB_PATH = Path(os.environ.get("LINGUA_DICT_DB_PATH", str(DATA_DIR / "lingua_dict.sqlite3")))
CACHE_DB_PATH = Path(os.environ.get("LINGUA_CACHE_DB_PATH", str(DATA_DIR / "lingua_cache.sqlite3")))

_dict_tls = threading.local()


def _dict_conn() -> sqlite3.Connection | None:
    """Return a cached thread-local read-only SQLite connection for sub-millisecond lookups."""
    conn: sqlite3.Connection | None = getattr(_dict_tls, "conn", None)
    if conn is not None:
        return conn
    if not DICT_DB_PATH.exists():
        return None
    conn = sqlite3.connect(f"file:{DICT_DB_PATH}?mode=ro", uri=True, timeout=10)
    conn.row_factory = sqlite3.Row
    try:
        conn.execute("PRAGMA cache_size = -16000")
        conn.execute("PRAGMA mmap_size = 134217728")
    except Exception:
        pass
    _dict_tls.conn = conn
    return conn


def dictionary_stats() -> dict[str, int]:
    empty = {"es": 0, "fr": 0, "la": 0, "zh": 0, "ja": 0, "ar": 0}
    conn = _dict_conn()
    if conn is None:
        return empty
    try:
        rows = conn.execute("SELECT lang, COUNT(*) AS cnt FROM entries GROUP BY lang").fetchall()
        counts = dict(empty)
        for row in rows:
            counts[row["lang"]] = int(row["cnt"])
        return counts
    except Exception:
        return empty


def _format_row(row: sqlite3.Row) -> dict[str, Any]:
    try:
        meanings = json.loads(row["meanings_json"])
    except Exception:
        meanings = []
    try:
        extra = json.loads(row["extra_json"])
    except Exception:
        extra = {}
    return {
        "id": row["id"],
        "lang": row["lang"],
        "headword": row["headword"],
        "reading": row["reading"] or "",
        "normalized": row["normalized"],
        "pos": row["pos"] or "",
        "meanings": meanings,
        "extra": extra,
        "freq": row["freq"],
    }


def lookup_exact(lang: str, surface_norm: str, limit: int = 8) -> list[dict[str, Any]]:
    """Return dictionary entries matching a normalized surface form or headword (strictly indexed)."""
    if not surface_norm:
        return []
    conn = _dict_conn()
    if conn is None:
        return []
    rows = conn.execute(
        """
        SELECT DISTINCT e.id, e.lang, e.headword, e.reading, e.normalized,
                        e.pos, e.meanings_json, e.extra_json, e.freq
        FROM forms f
        JOIN entries e ON e.id = f.entry_id
        WHERE f.lang = ? AND f.surface_norm = ?
        ORDER BY e.freq DESC, length(e.headword) ASC
        LIMIT ?
        """,
        (lang, surface_norm, limit),
    ).fetchall()
    if not rows:
        # Use indexed UNION instead of OR so SQLite never falls back to a full table scan
        rows = conn.execute(
            """
            SELECT id, lang, headword, reading, normalized,
                   pos, meanings_json, extra_json, freq
            FROM (
                SELECT id, lang, headword, reading, normalized,
                       pos, meanings_json, extra_json, freq
                FROM entries
                WHERE lang = ? AND normalized = ?
                UNION
                SELECT id, lang, headword, reading, normalized,
                       pos, meanings_json, extra_json, freq
                FROM entries
                WHERE lang = ? AND headword = ?
            )
            ORDER BY freq DESC, length(headword) ASC
            LIMIT ?
            """,
            (lang, surface_norm, lang, surface_norm, limit),
        ).fetchall()
    return [_format_row(r) for r in rows]


def lookup_many(lang: str, surfaces: list[str], limit_per_term: int = 4) -> dict[str, list[dict[str, Any]]]:
    """Batch-lookup normalized terms efficiently."""
    unique = [s for s in dict.fromkeys(surfaces) if s]
    if not unique:
        return {}
    conn = _dict_conn()
    if conn is None:
        return {}
    result: dict[str, list[dict[str, Any]]] = {s: [] for s in unique}
    # Chunk to stay well under SQLite variable limit
    for i in range(0, len(unique), 400):
        chunk = unique[i : i + 400]
        placeholders = ",".join("?" for _ in chunk)
        rows = conn.execute(
            f"""
            SELECT f.surface_norm, e.id, e.lang, e.headword, e.reading, e.normalized,
                   e.pos, e.meanings_json, e.extra_json, e.freq
            FROM forms f
            JOIN entries e ON e.id = f.entry_id
            WHERE f.lang = ? AND f.surface_norm IN ({placeholders})
            ORDER BY e.freq DESC
            """,
            [lang, *chunk],
        ).fetchall()
        seen: dict[str, set[int]] = {s: set() for s in chunk}
        for row in rows:
            s = row["surface_norm"]
            if len(result[s]) < limit_per_term and row["id"] not in seen[s]:
                seen[s].add(row["id"])
                result[s].append(_format_row(row))
    return result


# --- Cache DB for translations and grammar explanations ---

_cache_initialized = False


def _ensure_cache_db() -> sqlite3.Connection:
    global _cache_initialized
    CACHE_DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(CACHE_DB_PATH, timeout=10)
    if not _cache_initialized:
        conn.executescript(
            """
            PRAGMA journal_mode = WAL;
            CREATE TABLE IF NOT EXISTS translation_cache (
                cache_key TEXT PRIMARY KEY,
                result_json TEXT NOT NULL,
                cached_at INTEGER NOT NULL
            );
            CREATE TABLE IF NOT EXISTS explanation_cache (
                cache_key TEXT PRIMARY KEY,
                result_json TEXT NOT NULL,
                cached_at INTEGER NOT NULL
            );
            CREATE TABLE IF NOT EXISTS grammar_rule_cache (
                rule_key TEXT PRIMARY KEY,
                rule_text TEXT NOT NULL,
                cached_at INTEGER NOT NULL
            );
            """
        )
        conn.commit()
        _cache_initialized = True
    return conn


@contextmanager
def cache_db():
    conn = _ensure_cache_db()
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def digest_key(value: Any) -> str:
    encoded = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def get_cached(table: str, key_col: str, key: str) -> Any | None:
    try:
        with cache_db() as conn:
            row = conn.execute(f"SELECT result_json FROM {table} WHERE {key_col} = ?", (key,)).fetchone()
        return json.loads(row[0]) if row else None
    except Exception:
        return None


def set_cached(table: str, key_col: str, key: str, value: Any) -> None:
    try:
        with cache_db() as conn:
            conn.execute(
                f"INSERT OR REPLACE INTO {table} ({key_col}, result_json, cached_at) VALUES (?, ?, strftime('%s','now'))",
                (key, json.dumps(value, ensure_ascii=False)),
            )
    except Exception:
        pass
