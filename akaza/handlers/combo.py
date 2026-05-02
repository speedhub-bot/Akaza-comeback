"""Combo file / text handlers — entry points for a checking session."""

from __future__ import annotations

import asyncio
import logging
from typing import Dict

from telegram import InlineKeyboardButton, InlineKeyboardMarkup, Update
from telegram.ext import ContextTypes

from .. import config
from ..core.database import db
from ..core.queue import Job, queue
from ..services.checker import AkazaChecker
from ..services.proxy import PROXIES_LIST
from ..services.runner import make_runner

logger = logging.getLogger(__name__)

# Per-user transient state.  Keyed by user_id.
user_proxies: Dict[int, list[str]] = {}
pending_files: Dict[int, str] = {}


async def handle_text(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Catch keywords-mode text + general fall-through."""
    if update.message is None or update.effective_user is None:
        return
    uid = update.effective_user.id
    if db.is_banned(uid):
        return
    settings = db.get_user_settings(uid)
    text = (update.message.text or "").strip()
    if settings.get("is_adding_kw"):
        words = [w.strip() for w in text.replace(",", " ").split() if w.strip()]
        if not words:
            return
        existing = settings.get("keywords", []) or []
        merged = list(dict.fromkeys(existing + words))
        db.update_settings(uid, keywords=merged)
        await update.message.reply_text(
            f"\u2705 Added <code>{len(words)}</code> keywords. "
            f"Send /skw to stop adding.",
            parse_mode="HTML",
        )


async def handle_document(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Receive a .txt — ask whether it's a combo or a proxy list."""
    if update.message is None or update.effective_user is None:
        return
    uid = update.effective_user.id
    if db.is_banned(uid):
        return
    doc = update.message.document
    if not doc or not (doc.file_name or "").lower().endswith(".txt"):
        return
    file = await context.bot.get_file(doc.file_id)
    content = (await file.download_as_bytearray()).decode("utf-8", "ignore")
    caption = (update.message.caption or "").lower()

    if "prox" in caption:
        raw = [ln.strip() for ln in content.splitlines() if ln.strip()]
        user_proxies[uid] = raw
        await update.message.reply_text(
            f"\u2705 Loaded <code>{len(raw)}</code> proxies.",
            parse_mode="HTML",
        )
        return

    pending_files[uid] = content
    kbd = [
        [
            InlineKeyboardButton("\U0001f4c1 Combo List", callback_data="set_combo"),
            InlineKeyboardButton("\U0001f50c Proxy List", callback_data="set_proxy"),
        ]
    ]
    await update.message.reply_text(
        f"\u2754 <b>File:</b> <code>{doc.file_name}</code>\nSelect type:",
        reply_markup=InlineKeyboardMarkup(kbd),
        parse_mode="HTML",
    )


async def start_session(update: Update, context: ContextTypes.DEFAULT_TYPE,
                        text: str | None = None) -> None:
    """Kick off a checking session — submits a Job to the queue.

    Called from:
    * the text handler when a user pastes ``email:pass`` directly,
    * the document callback after they pick "Combo List".
    """
    if update.effective_user is None:
        return
    uid = update.effective_user.id
    if db.is_banned(uid):
        return

    user = update.effective_user
    user_handle = f"@{user.username}" if user.username else (user.first_name or str(uid))

    # Source of combo lines.
    if text is None:
        text = pending_files.pop(uid, "")
    lines = [ln.strip() for ln in (text or "").splitlines() if ":" in ln]
    if not lines:
        if update.message:
            await update.message.reply_text(
                "\u26a0\ufe0f No valid <code>email:pass</code> lines found.",
                parse_mode="HTML",
            )
        return

    # Tier-aware caps.
    is_admin = db.is_admin(uid)
    is_premium = db.has_access(uid)
    cap_lines = config.file_size_cap_lines(is_admin, is_premium)
    if cap_lines is not None and len(lines) > cap_lines:
        await _reply(update,
            f"\u26a0\ufe0f File too large: <code>{len(lines)}</code> lines, "
            f"your tier limit is <code>{cap_lines}</code>.",
        )
        return

    # Credit check.
    if not is_admin:
        credits = db.get_credits(uid)
        if credits < len(lines):
            await _reply(update,
                f"\u26a0\ufe0f <b>Insufficient Credits!</b>\n"
                f"You need <code>{len(lines)}</code> but have "
                f"<code>{credits}</code>.\n"
                f"\U0001f6d2 Contact @Akaza_isnt to top up.",
            )
            return

    settings = db.get_user_settings(uid)

    # Initial status message — runner will edit it live.
    status_msg = await _reply(
        update,
        "\U0001f680 <b>Queued\u2026</b>",
        parse_mode="HTML",
    )
    if status_msg is None:
        return

    runner = make_runner(
        bot=context.bot,
        uid=uid,
        user_handle=user_handle,
        lines=lines,
        user_proxies=user_proxies.get(uid, []),
        status_msg=status_msg,
        keywords=settings.get("keywords", []) or [],
        fast_mode=bool(settings.get("fast_mode")),
        threads=int(settings.get("threads", 10)),
    )

    job = queue.submit(
        user_id=uid,
        is_admin=is_admin,
        is_premium=is_premium,
        coro_factory=runner,
        label=f"check:{len(lines)}",
    )

    pos = queue.position(uid)
    if pos > 0:
        try:
            await status_msg.edit_text(
                f"\u23f3 <b>Queued</b>\n\n"
                f"\U0001f194 <code>{job.job_id}</code>\n"
                f"\U0001f4cd Position: <code>#{pos}</code>\n"
                f"<i>Auto-starts when a slot frees up.</i>",
                parse_mode="HTML",
                reply_markup=InlineKeyboardMarkup(
                    [[InlineKeyboardButton(
                        "\u274c Cancel", callback_data=f"cancel_{job.job_id}"
                    )]]
                ),
            )
        except Exception:
            pass

    # Tidy proxies bookkeeping when the job finishes (don't await — fire-and-forget).
    asyncio.create_task(_cleanup_after(job, uid))


async def _cleanup_after(job: Job, uid: int) -> None:
    await job.done_event.wait()
    user_proxies.pop(uid, None)


async def _reply(update: Update, text: str, parse_mode: str = "HTML"):
    if update.callback_query and update.callback_query.message:
        return await update.callback_query.message.reply_text(
            text, parse_mode=parse_mode
        )
    if update.message:
        return await update.message.reply_text(text, parse_mode=parse_mode)
    return None
