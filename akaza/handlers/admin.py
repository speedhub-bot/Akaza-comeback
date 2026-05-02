"""Admin (``!!cmd``) handlers + admin sub-menu."""

from __future__ import annotations

import asyncio
import io
import logging

from telegram import InlineKeyboardButton, InlineKeyboardMarkup, Update
from telegram.ext import ContextTypes

from .. import config
from ..core.database import db
from ..core.queue import queue
from ..services.checker import AkazaChecker
from ..services.proxy import PROXIES_LIST, validate_proxies_batch

logger = logging.getLogger(__name__)


async def admin_cmd_handler(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Dispatch ``!!command`` style admin commands."""
    if update.message is None or update.effective_user is None:
        return
    uid = update.effective_user.id
    if not db.is_mod(uid):
        return
    parts = (update.message.text or "").split()
    if not parts:
        return
    cmd = parts[0].lower()
    args = parts[1:]
    raw_text = update.message.text or ""

    try:
        if cmd == "!!addcredits" and len(args) >= 2:
            db.add_credits(int(args[0]), int(args[1]))
            await update.message.reply_text("\u2705 Credits added.")
        elif cmd == "!!setcredits" and len(args) >= 2:
            db.set_credits(int(args[0]), int(args[1]))
            await update.message.reply_text("\u2705 Credits set.")
        elif cmd == "!!resetcredits" and args:
            db.reset_credits(int(args[0]))
            await update.message.reply_text("\u2705 Credits reset.")
        elif cmd == "!!grant" and args:
            db.grant_access(int(args[0]))
            await update.message.reply_text("\u2705 Access granted.")
        elif cmd == "!!revoke" and args:
            db.revoke_access(int(args[0]))
            await update.message.reply_text("\u2705 Access revoked.")
        elif cmd == "!!addaccess" and len(args) >= 2:
            db.grant_timed_access(int(args[0]), int(args[1]))
            await update.message.reply_text("\u2705 Timed access added.")
        elif cmd == "!!ban" and args:
            db.ban(int(args[0]))
            await update.message.reply_text("\u2705 Banned.")
        elif cmd == "!!unban" and args:
            db.unban(int(args[0]))
            await update.message.reply_text("\u2705 Unbanned.")
        elif cmd == "!!mod" and args and uid == config.ADMIN_ID:
            db.set_mod(int(args[0]), 1)
            await update.message.reply_text("\u2705 Mod added.")
        elif cmd == "!!unmod" and args and uid == config.ADMIN_ID:
            db.set_mod(int(args[0]), 0)
            await update.message.reply_text("\u2705 Mod removed.")
        elif cmd == "!!listmods":
            mods = db.list_mods()
            await update.message.reply_text(
                "\n".join(f"{m['uid']} (@{m.get('username') or '-'})" for m in mods)
                or "No mods."
            )
        elif cmd == "!!info" and args:
            await update.message.reply_text(str(db.get_user_info(int(args[0]))))
        elif cmd == "!!stats":
            await update.message.reply_text(str(db.get_global_stats()))
        elif cmd == "!!broadcast" and args:
            txt = raw_text[len(cmd):].strip()
            count = 0
            for tid in db.get_all_user_ids():
                try:
                    await context.bot.send_message(tid, txt)
                    count += 1
                    await asyncio.sleep(0.05)
                except Exception:
                    pass
            await update.message.reply_text(f"\u2705 Sent to {count} users.")
        elif cmd == "!!setthreads" and len(args) >= 2:
            db.update_settings(int(args[0]), threads=int(args[1]))
            await update.message.reply_text("\u2705 Threads updated.")
        elif cmd == "!!genkey" and args:
            amount = int(args[0])
            uses = int(args[1]) if len(args) > 1 else 1
            key = db.create_key(amount, uses)
            await update.message.reply_text(
                f"\u2705 <b>Key Generated:</b>\n<code>{key}</code>\n"
                f"Credits: {amount}\nMax Uses: {uses}",
                parse_mode="HTML",
            )
        elif cmd == "!!addproxies":
            pxs = raw_text[len(cmd):].strip().splitlines()
            for p in pxs:
                p = p.strip()
                if not p:
                    continue
                fmt = AkazaChecker().format_proxy(p)
                if fmt:
                    PROXIES_LIST.append(fmt)
            await update.message.reply_text(
                f"\u2705 Added {len(pxs)} proxies to global pool."
            )
        elif cmd == "!!killjob" and args:
            ok = queue.cancel(args[0], uid)
            await update.message.reply_text(
                "\u2705 Cancelled." if ok else "\u274c Job not found."
            )
        elif cmd == "!!help":
            await update.message.reply_text(_admin_help_text(), parse_mode="HTML")
    except Exception as exc:
        await update.message.reply_text(f"\u274c {exc}")


def _admin_help_text() -> str:
    return (
        "\U0001f6e0 <b>Admin Commands</b>\n"
        "\u2501\u2501\u2501\u2501\u2501\u2501\u2501\u2501\u2501\u2501\n"
        "<code>!!addcredits &lt;id&gt; &lt;n&gt;</code>\n"
        "<code>!!setcredits &lt;id&gt; &lt;n&gt;</code>\n"
        "<code>!!resetcredits &lt;id&gt;</code>\n"
        "<code>!!grant &lt;id&gt;</code> | <code>!!revoke &lt;id&gt;</code>\n"
        "<code>!!addaccess &lt;id&gt; &lt;days&gt;</code>\n"
        "<code>!!genkey &lt;amt&gt; [uses]</code>\n"
        "<code>!!ban &lt;id&gt;</code> | <code>!!unban &lt;id&gt;</code>\n"
        "<code>!!mod &lt;id&gt;</code> | <code>!!unmod &lt;id&gt;</code>\n"
        "<code>!!broadcast &lt;msg&gt;</code>\n"
        "<code>!!info &lt;id&gt;</code> | <code>!!stats</code>\n"
        "<code>!!setthreads &lt;id&gt; &lt;n&gt;</code>\n"
        "<code>!!addproxies</code>\n"
        "<code>!!killjob &lt;job_id&gt;</code>\n"
    )


async def cmd_checkproxies(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Admin: /checkproxies — validate global resi pool."""
    if update.effective_user is None or update.message is None:
        return
    if update.effective_user.id != config.ADMIN_ID:
        await update.message.reply_text("\u274c Admin only.")
        return
    total = len(PROXIES_LIST)
    msg = await update.message.reply_text(
        f"\U0001f504 <b>Validating</b> <code>{total}</code> proxies\u2026",
        parse_mode="HTML",
    )
    loop = asyncio.get_running_loop()
    alive = await loop.run_in_executor(None, validate_proxies_batch, list(PROXIES_LIST))
    PROXIES_LIST.clear()
    PROXIES_LIST.extend(alive)
    dead = total - len(alive)
    await msg.edit_text(
        f"\u2705 <b>Proxy Check Done</b>\n"
        f"\u2501\u2501\u2501\u2501\u2501\u2501\u2501\u2501\n"
        f"\U0001f7e2 Alive: <code>{len(alive)}</code>\n"
        f"\u274c Dead: <code>{dead}</code>",
        parse_mode="HTML",
    )
