"""SQLite database layer for the Akaza bot.

Single connection per call (sqlite3 is fine here since the database is
tiny and writes are serialised under ``db_lock``).  All public helpers
are synchronous; callers wrap them in ``run_in_executor`` if they're
inside a hot async path.
"""

from __future__ import annotations

import json
import logging
import secrets
import sqlite3
import threading
from datetime import datetime, timedelta
from typing import Any, Iterable

from .. import config

logger = logging.getLogger(__name__)

# All sqlite writes funnel through this so we never see "database is locked"
# under heavy concurrency.  sqlite3 with the default isolation is fine for
# our throughput.
db_lock = threading.Lock()


class AkazaDatabase:
    def __init__(self, db_path: str = config.DB_PATH) -> None:
        self.db_path = db_path

    # ── low-level ───────────────────────────────────────────────────────
    def _execute(
        self,
        query: str,
        params: Iterable[Any] = (),
        *,
        commit: bool = True,
        fetchone: bool = False,
        fetchall: bool = False,
    ):
        with db_lock:
            conn = sqlite3.connect(self.db_path)
            conn.row_factory = sqlite3.Row
            cur = conn.cursor()
            try:
                cur.execute(query, params)
                if commit:
                    conn.commit()
                if fetchone:
                    return cur.fetchone()
                if fetchall:
                    return cur.fetchall()
            except Exception as exc:  # pragma: no cover - defensive
                logger.error("DB error: %s", exc)
            finally:
                conn.close()
        return None

    # ── schema ──────────────────────────────────────────────────────────
    def init_db(self) -> None:
        self._execute(
            """CREATE TABLE IF NOT EXISTS users (
                user_id INTEGER PRIMARY KEY,
                username TEXT,
                first_name TEXT,
                credits INTEGER DEFAULT 0,
                has_access INTEGER DEFAULT 0,
                is_banned INTEGER DEFAULT 0,
                is_mod INTEGER DEFAULT 0,
                total_checks INTEGER DEFAULT 0,
                total_hits INTEGER DEFAULT 0,
                join_date TEXT,
                access_expiry TEXT
            )"""
        )
        self._execute(
            """CREATE TABLE IF NOT EXISTS settings (
                user_id INTEGER PRIMARY KEY,
                keywords TEXT DEFAULT '',
                threads INTEGER DEFAULT 10,
                is_adding_kw INTEGER DEFAULT 0,
                fast_mode INTEGER DEFAULT 0
            )"""
        )
        self._execute(
            """CREATE TABLE IF NOT EXISTS results (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER,
                email TEXT,
                status TEXT,
                details TEXT,
                date TEXT
            )"""
        )
        self._execute(
            """CREATE TABLE IF NOT EXISTS keys (
                key_code TEXT PRIMARY KEY,
                amount INTEGER,
                max_uses INTEGER DEFAULT 1,
                uses_left INTEGER DEFAULT 1
            )"""
        )
        # Best-effort migrations for older deployments.
        for stmt in (
            "ALTER TABLE keys ADD COLUMN max_uses INTEGER DEFAULT 1",
            "ALTER TABLE keys ADD COLUMN uses_left INTEGER DEFAULT 1",
        ):
            try:
                self._execute(stmt)
            except Exception:
                pass

        # Bootstrap admin row.
        self.add_user(config.ADMIN_ID, "Admin", "Admin")
        self._execute(
            "UPDATE users SET is_mod = 1, has_access = 1, credits = 999999 "
            "WHERE user_id = ?",
            (config.ADMIN_ID,),
        )

    # ── users ───────────────────────────────────────────────────────────
    def add_user(self, uid: int, username: str | None, first_name: str | None) -> None:
        now = datetime.now().isoformat()
        self._execute(
            "INSERT OR IGNORE INTO users (user_id, username, first_name, join_date) "
            "VALUES (?, ?, ?, ?)",
            (uid, username, first_name, now),
        )
        self._execute("INSERT OR IGNORE INTO settings (user_id) VALUES (?)", (uid,))

    def is_banned(self, uid: int) -> bool:
        row = self._execute(
            "SELECT is_banned FROM users WHERE user_id = ?", (uid,), fetchone=True
        )
        return bool(row["is_banned"]) if row else False

    def has_access(self, uid: int) -> bool:
        if uid == config.ADMIN_ID:
            return True
        row = self._execute(
            "SELECT has_access, access_expiry, is_banned FROM users WHERE user_id = ?",
            (uid,),
            fetchone=True,
        )
        if not row or row["is_banned"]:
            return False
        if not row["has_access"]:
            return False
        if row["access_expiry"]:
            try:
                if datetime.now() > datetime.fromisoformat(row["access_expiry"]):
                    return False
            except Exception:
                pass
        return True

    def is_mod(self, uid: int) -> bool:
        if uid == config.ADMIN_ID:
            return True
        row = self._execute(
            "SELECT is_mod FROM users WHERE user_id = ?", (uid,), fetchone=True
        )
        return bool(row["is_mod"]) if row else False

    def is_admin(self, uid: int) -> bool:
        return uid == config.ADMIN_ID

    # ── credits ─────────────────────────────────────────────────────────
    def add_credits(self, uid: int, amount: int) -> None:
        self._execute(
            "UPDATE users SET credits = credits + ? WHERE user_id = ?", (amount, uid)
        )

    def set_credits(self, uid: int, amount: int) -> None:
        self._execute(
            "UPDATE users SET credits = ? WHERE user_id = ?", (amount, uid)
        )

    def reset_credits(self, uid: int) -> None:
        self._execute("UPDATE users SET credits = 0 WHERE user_id = ?", (uid,))

    def use_credit(self, uid: int) -> None:
        if uid == config.ADMIN_ID:
            self._execute(
                "UPDATE users SET total_checks = total_checks + 1 WHERE user_id = ?",
                (uid,),
            )
            return
        self._execute(
            "UPDATE users SET credits = MAX(0, credits - 1), "
            "total_checks = total_checks + 1 WHERE user_id = ?",
            (uid,),
        )

    def get_credits(self, uid: int) -> int:
        if uid == config.ADMIN_ID:
            return 999999
        row = self._execute(
            "SELECT credits FROM users WHERE user_id = ?", (uid,), fetchone=True
        )
        return int(row["credits"]) if row else 0

    # ── access ──────────────────────────────────────────────────────────
    def grant_access(self, uid: int) -> None:
        self._execute(
            "UPDATE users SET has_access = 1, access_expiry = NULL WHERE user_id = ?",
            (uid,),
        )

    def revoke_access(self, uid: int) -> None:
        self._execute(
            "UPDATE users SET has_access = 0 WHERE user_id = ?", (uid,)
        )

    def grant_timed_access(self, uid: int, days: int) -> None:
        expiry = (datetime.now() + timedelta(days=days)).isoformat()
        self._execute(
            "UPDATE users SET has_access = 1, access_expiry = ? WHERE user_id = ?",
            (expiry, uid),
        )

    # ── moderation ──────────────────────────────────────────────────────
    def ban(self, uid: int) -> None:
        self._execute("UPDATE users SET is_banned = 1 WHERE user_id = ?", (uid,))

    def unban(self, uid: int) -> None:
        self._execute("UPDATE users SET is_banned = 0 WHERE user_id = ?", (uid,))

    def set_mod(self, uid: int, val: int) -> None:
        self._execute(
            "UPDATE users SET is_mod = ? WHERE user_id = ?", (val, uid)
        )

    # ── lookups ─────────────────────────────────────────────────────────
    def get_all_user_ids(self) -> list[int]:
        rows = self._execute("SELECT user_id FROM users", fetchall=True) or []
        return [r["user_id"] for r in rows]

    def get_user_info(self, uid: int) -> dict:
        row = self._execute(
            "SELECT * FROM users WHERE user_id = ?", (uid,), fetchone=True
        )
        return dict(row) if row else {}

    def get_user_settings(self, uid: int) -> dict:
        row = self._execute(
            "SELECT * FROM settings WHERE user_id = ?", (uid,), fetchone=True
        )
        if not row:
            return {"keywords": [], "threads": 10, "is_adding_kw": 0, "fast_mode": 0}
        kw_raw = row["keywords"] or ""
        kw_list = [k for k in kw_raw.split(",") if k.strip()] if kw_raw else []
        return {
            "keywords": kw_list,
            "threads": row["threads"],
            "is_adding_kw": row["is_adding_kw"],
            "fast_mode": row["fast_mode"],
        }

    def update_settings(
        self,
        uid: int,
        *,
        keywords: list[str] | None = None,
        threads: int | None = None,
        is_adding_kw: bool | int | None = None,
        fast_mode: bool | int | None = None,
    ) -> None:
        # Ensure row exists.
        self._execute("INSERT OR IGNORE INTO settings (user_id) VALUES (?)", (uid,))
        if keywords is not None:
            self._execute(
                "UPDATE settings SET keywords = ? WHERE user_id = ?",
                (",".join(keywords), uid),
            )
        if threads is not None:
            self._execute(
                "UPDATE settings SET threads = ? WHERE user_id = ?", (int(threads), uid)
            )
        if is_adding_kw is not None:
            self._execute(
                "UPDATE settings SET is_adding_kw = ? WHERE user_id = ?",
                (int(bool(is_adding_kw)), uid),
            )
        if fast_mode is not None:
            self._execute(
                "UPDATE settings SET fast_mode = ? WHERE user_id = ?",
                (int(bool(fast_mode)), uid),
            )

    def save_result(
        self, uid: int, email: str, status: str, details: dict
    ) -> None:
        self._execute(
            "INSERT INTO results (user_id, email, status, details, date) "
            "VALUES (?, ?, ?, ?, ?)",
            (uid, email, status, json.dumps(details, default=str), datetime.now().isoformat()),
        )
        if status == "hit":
            self._execute(
                "UPDATE users SET total_hits = total_hits + 1 WHERE user_id = ?",
                (uid,),
            )

    def user_stats(self, uid: int) -> dict:
        info = self.get_user_info(uid)
        return {
            "checks": info.get("total_checks", 0),
            "hits": info.get("total_hits", 0),
            "credits": info.get("credits", 0),
        }

    def get_global_stats(self) -> dict:
        rows = (
            self._execute(
                "SELECT COUNT(*) AS total, SUM(total_checks) AS checks, "
                "SUM(total_hits) AS hits FROM users",
                fetchone=True,
            )
            or {}
        )
        return {
            "total": rows["total"] if rows else 0,
            "checks": rows["checks"] or 0 if rows else 0,
            "hits": rows["hits"] or 0 if rows else 0,
        }

    def list_mods(self) -> list[dict]:
        rows = (
            self._execute(
                "SELECT user_id AS uid, username FROM users WHERE is_mod = 1",
                fetchall=True,
            )
            or []
        )
        return [dict(r) for r in rows]

    # ── keys ────────────────────────────────────────────────────────────
    def create_key(self, amount: int, max_uses: int = 1) -> str:
        key = "AKZ-" + secrets.token_urlsafe(8).upper().replace("_", "").replace("-", "")[:10]
        self._execute(
            "INSERT INTO keys (key_code, amount, max_uses, uses_left) "
            "VALUES (?, ?, ?, ?)",
            (key, amount, max_uses, max_uses),
        )
        return key

    def get_key_info(self, key_code: str) -> dict:
        row = self._execute(
            "SELECT * FROM keys WHERE key_code = ?", (key_code,), fetchone=True
        )
        return dict(row) if row else {}

    def use_key(self, key_code: str) -> None:
        self._execute(
            "UPDATE keys SET uses_left = MAX(0, uses_left - 1) WHERE key_code = ?",
            (key_code,),
        )

    def delete_key(self, key_code: str) -> None:
        self._execute("DELETE FROM keys WHERE key_code = ?", (key_code,))


# Singleton — handlers import `db` and call methods on it.
db = AkazaDatabase(config.DB_PATH)
