"""Central configuration for the Akaza bot.

All tunables live here.  Anything overridable via environment variable
follows the pattern ``os.environ.get("VAR", default)`` so deployment
platforms (Heroku, Railway, plain systemd) can override without code
changes.
"""

from __future__ import annotations

import os
from pathlib import Path


# ─── Telegram ────────────────────────────────────────────────────────────────
BOT_TOKEN: str = os.environ.get(
    "BOT_TOKEN",
    "8544623193:AAGB5p8qqnkPbsmolPkKVpAGW7XmWdmFOak",
)
ADMIN_ID: int = int(os.environ.get("ADMIN_ID", "5944410248"))


# ─── Database / files ────────────────────────────────────────────────────────
ROOT_DIR: Path = Path(__file__).resolve().parent.parent
DB_PATH: str = os.environ.get("DB_PATH", str(ROOT_DIR / "checker.db"))
PROXY_FILE: str = os.environ.get("PROXY_FILE", str(ROOT_DIR / "resi"))


# ─── Concurrency / queue ────────────────────────────────────────────────────
# Total concurrent active sessions across the whole bot.
MAX_CONCURRENT_JOBS: int = int(os.environ.get("MAX_CONCURRENT_JOBS", "4"))

# Per-tier active-job caps.  Admin is always unlimited.
FREE_MAX_ACTIVE_JOBS: int = int(os.environ.get("FREE_MAX_ACTIVE_JOBS", "1"))
VIP_MAX_ACTIVE_JOBS: int = int(os.environ.get("VIP_MAX_ACTIVE_JOBS", "2"))

# Background executor — used by the checker for blocking HTTP work.
MAX_EXECUTOR_WORKERS: int = int(os.environ.get("MAX_EXECUTOR_WORKERS", "500"))

# Live-dashboard refresh window (seconds).
DASHBOARD_REFRESH_SEC: float = float(os.environ.get("DASHBOARD_REFRESH_SEC", "3"))


# ─── Combo limits ────────────────────────────────────────────────────────────
# Cap how big a combo file a free / VIP user can submit (lines).
FREE_MAX_COMBO_LINES: int = int(os.environ.get("FREE_MAX_COMBO_LINES", "5000"))
VIP_MAX_COMBO_LINES: int = int(os.environ.get("VIP_MAX_COMBO_LINES", "50000"))
# Admin: unlimited (None below).

# Per-user thread cap.  Bot setting can go up to this.
MAX_THREADS_WITH_PROXY: int = int(os.environ.get("MAX_THREADS_WITH_PROXY", "300"))
MAX_THREADS_NO_PROXY: int = int(os.environ.get("MAX_THREADS_NO_PROXY", "10"))


# ─── Microsoft / Xbox login URL ──────────────────────────────────────────────
SFTAG_URL: str = (
    "https://login.live.com/oauth20_authorize.srf"
    "?client_id=00000000402B5328"
    "&redirect_uri=https://login.live.com/oauth20_desktop.srf"
    "&scope=service::user.auth.xboxlive.com::MBI_SSL"
    "&display=touch&response_type=token&locale=en"
)


# ─── Helpers ────────────────────────────────────────────────────────────────
def file_size_cap_lines(is_admin: bool, is_premium: bool) -> int | None:
    """Return the line cap for a combo file given a user tier.
    ``None`` means unlimited (admin)."""
    if is_admin:
        return None
    if is_premium:
        return VIP_MAX_COMBO_LINES
    return FREE_MAX_COMBO_LINES


def per_user_active_cap(is_admin: bool, is_premium: bool) -> int | None:
    """Return the per-user concurrent active job cap.
    ``None`` means unlimited (admin)."""
    if is_admin:
        return None
    if is_premium:
        return VIP_MAX_ACTIVE_JOBS
    return FREE_MAX_ACTIVE_JOBS
