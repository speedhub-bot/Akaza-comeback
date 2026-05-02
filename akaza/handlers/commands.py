"""Slash-command handlers (other than /start)."""

from __future__ import annotations

from telegram import Update
from telegram.ext import ContextTypes

from .. import config
from ..core.database import db
from .combo import start_session


async def cmd_threads(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if update.message is None or update.effective_user is None:
        return
    if not context.args:
        await update.message.reply_text("Usage: /threads <number>")
        return
    try:
        n = int(context.args[0])
    except ValueError:
        await update.message.reply_text("Number please.")
        return
    n = max(1, min(n, config.MAX_THREADS_WITH_PROXY))
    db.update_settings(update.effective_user.id, threads=n)
    await update.message.reply_text(f"\u2705 Threads set to {n}.")


async def cmd_fastmode(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if update.message is None or update.effective_user is None:
        return
    uid = update.effective_user.id
    s = db.get_user_settings(uid)
    new = not s["fast_mode"]
    db.update_settings(uid, fast_mode=new)
    await update.message.reply_text(f"\u2705 Fast Mode {'ON' if new else 'OFF'}.")


async def cmd_skw(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if update.effective_user is None or update.message is None:
        return
    db.update_settings(update.effective_user.id, is_adding_kw=False)
    await update.message.reply_text("\u2705 Stopped.")


async def cmd_ckw(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if update.effective_user is None or update.message is None:
        return
    db.update_settings(update.effective_user.id, keywords=[])
    await update.message.reply_text("\u2705 Cleared.")


async def cmd_addkw(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if update.effective_user is None or update.message is None:
        return
    if not context.args:
        await update.message.reply_text("Usage: /addkw word1 word2 ...")
        return
    uid = update.effective_user.id
    s = db.get_user_settings(uid)
    merged = list(dict.fromkeys((s.get("keywords") or []) + list(context.args)))
    db.update_settings(uid, keywords=merged)
    await update.message.reply_text(f"\u2705 Added {len(context.args)} keywords.")


async def cmd_keywords(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if update.effective_user is None or update.message is None:
        return
    if not context.args:
        await update.message.reply_text("Usage: /keywords word1 word2 ...")
        return
    db.update_settings(update.effective_user.id, keywords=list(set(context.args)))
    await update.message.reply_text("\u2705 Keywords updated.")


async def cmd_check(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if update.effective_user is None or update.message is None:
        return
    if not context.args or ":" not in context.args[0]:
        await update.message.reply_text("Usage: /check email:pass")
        return
    await start_session(update, context, context.args[0])


async def cmd_redeem(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if update.effective_user is None or update.message is None:
        return
    uid = update.effective_user.id
    if db.is_banned(uid):
        return
    if not context.args:
        await update.message.reply_text("Usage: /redeem KEY")
        return
    code = context.args[0]
    info = db.get_key_info(code)
    if info and info.get("uses_left", 0) > 0:
        amount = int(info["amount"])
        db.add_credits(uid, amount)
        db.use_key(code)
        await update.message.reply_text(
            f"\u2705 <b>Redeemed!</b> +{amount} credits.", parse_mode="HTML"
        )
    else:
        await update.message.reply_text(
            "\u274c Invalid or already redeemed.", parse_mode="HTML"
        )


async def cmd_cancel(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Cancel one of the user's running jobs by job_id."""
    if update.effective_user is None or update.message is None:
        return
    if not context.args:
        await update.message.reply_text("Usage: /cancel <job_id>")
        return
    from ..core.queue import queue
    ok = queue.cancel(context.args[0], update.effective_user.id)
    await update.message.reply_text(
        "\u2705 Cancelled." if ok else "\u274c Job not found / not yours."
    )
