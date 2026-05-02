"""/start handler — main menu."""

from __future__ import annotations

from datetime import datetime

from telegram import InlineKeyboardButton, InlineKeyboardMarkup, Update
from telegram.ext import ContextTypes

from .. import config
from ..core.database import db
from ..core.queue import queue
from ..core.ui import tier_badge


async def start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    user = update.effective_user
    if user is None:
        return
    uid = user.id
    db.add_user(uid, user.username, user.first_name)
    if db.is_banned(uid):
        return
    db.update_settings(uid, is_adding_kw=False)

    info = db.get_user_info(uid)
    settings = db.get_user_settings(uid)
    is_mod = db.is_mod(uid)
    has_acc = bool(info.get("has_access", 0))
    badge = tier_badge(uid, info.get("credits", 0), has_acc, is_mod)

    pos = queue.position(uid)
    queue_line = f"\n\u23f3 <b>Queue:</b> <code>#{pos}</code>" if pos else ""
    expiry_line = ""
    if info.get("access_expiry"):
        try:
            d = (datetime.fromisoformat(info["access_expiry"]) - datetime.now()).days
            expiry_line = f"\n\U0001f4c5 <b>Access:</b> <code>{max(0, d)} days left</code>"
        except Exception:
            pass

    msg = (
        f"\U0001f4a0 <b>AKAZA Premium Checker</b>  {badge}\n"
        f"\u2501\u2501\u2501\u2501\u2501\u2501\u2501\u2501\u2501\u2501\u2501\u2501\u2501\u2501\u2501\u2501\u2501\u2501\n"
        f"\U0001f464 <b>User:</b>     <code>{user.first_name}</code>\n"
        f"\U0001f4b0 <b>Credits:</b>  <code>{info.get('credits', 0)}</code>\n"
        f"\u2699\ufe0f <b>Threads:</b>  <code>{settings['threads']}</code>  \u2502  "
        f"\u26a1 <b>Fast:</b> <code>{'ON' if settings['fast_mode'] else 'OFF'}</code>\n"
        f"\U0001f50d <b>Keywords:</b> <code>{len(settings['keywords'])}</code>"
        f"{expiry_line}{queue_line}\n"
        f"\u2501\u2501\u2501\u2501\u2501\u2501\u2501\u2501\u2501\u2501\u2501\u2501\u2501\u2501\u2501\u2501\u2501\u2501\n"
        f"\U0001f6e1\ufe0f <i>Microsoft &amp; Gaming validator \u00b7 @Akaza_isnt</i>"
    )
    kbd = [
        [
            InlineKeyboardButton("\U0001f4ca Stats", callback_data="stats"),
            InlineKeyboardButton("\u2699\ufe0f Settings", callback_data="settings"),
        ],
        [
            InlineKeyboardButton("\U0001f50d Keywords", callback_data="kw_menu"),
            InlineKeyboardButton("\U0001f310 Proxy", callback_data="proxy_menu"),
        ],
        [
            InlineKeyboardButton("\U0001f4b3 Redeem Key", callback_data="redeem_prompt"),
            InlineKeyboardButton("\U0001f4d6 Help", callback_data="help"),
        ],
    ]
    if is_mod:
        kbd.append([InlineKeyboardButton("\U0001f6e1\ufe0f Admin", callback_data="admin")])

    if update.callback_query:
        try:
            await update.callback_query.edit_message_text(
                msg, reply_markup=InlineKeyboardMarkup(kbd), parse_mode="HTML"
            )
            return
        except Exception:
            pass
    if update.message:
        await update.message.reply_text(
            msg, reply_markup=InlineKeyboardMarkup(kbd), parse_mode="HTML"
        )


async def help_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    text = (
        "<b>\U0001f4d6 Akaza Help</b>\n\n"
        "1. Send a combo file (<code>.txt</code>) or paste a single "
        "<code>email:pass</code> line.\n"
        "2. The bot deducts 1 credit per line checked.\n"
        "3. Hits are streamed back live; full reports arrive when the "
        "session finishes.\n\n"
        "<b>Tiers</b>\n"
        f"\u2022 \u26aa Free \u2014 {config.FREE_MAX_ACTIVE_JOBS} active job\n"
        f"\u2022 \U0001f48e Premium \u2014 {config.VIP_MAX_ACTIVE_JOBS} active jobs\n"
        f"\u2022 \U0001f451 Admin \u2014 unlimited\n\n"
        "<b>Commands</b>\n"
        "/start \u2014 main menu\n"
        "/threads N \u2014 set threads\n"
        "/fastmode \u2014 toggle inbox-skip mode\n"
        "/addkw word1 word2 \u2014 add inbox keywords\n"
        "/redeem KEY \u2014 redeem credits\n"
    )
    if update.callback_query:
        await update.callback_query.edit_message_text(
            text, parse_mode="HTML",
            reply_markup=InlineKeyboardMarkup(
                [[InlineKeyboardButton("\U0001f519 Back", callback_data="back")]]
            ),
        )
    elif update.message:
        await update.message.reply_text(text, parse_mode="HTML")
