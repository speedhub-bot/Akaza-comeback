"""Inline-keyboard callback router."""

from __future__ import annotations

import logging
from datetime import datetime

from telegram import InlineKeyboardButton, InlineKeyboardMarkup, Update
from telegram.ext import ContextTypes

from .. import config
from ..core.database import db
from ..core.queue import queue
from ..services.checker import AkazaChecker
from ..services.proxy import PROXIES_LIST
from .combo import pending_files, start_session, user_proxies
from .start import start

logger = logging.getLogger(__name__)


def _back_kbd() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        [[InlineKeyboardButton("\U0001f519 Back", callback_data="back")]]
    )


async def cb_handler(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    q = update.callback_query
    if q is None or q.from_user is None:
        return
    await q.answer()
    uid = q.from_user.id
    data = q.data or ""

    # ── cancel a job ────────────────────────────────────────────────────
    if data.startswith("cancel_"):
        job_id = data.split("_", 1)[1]
        ok = queue.cancel(job_id, uid)
        try:
            await q.answer(
                "Cancelling\u2026" if ok else "Not your job.", show_alert=not ok
            )
        except Exception:
            pass
        if ok:
            try:
                await q.edit_message_reply_markup(reply_markup=None)
            except Exception:
                pass
        return

    if data == "back":
        await start(update, context)
        return

    if data == "stats":
        st = db.user_stats(uid)
        info = db.get_user_info(uid)
        pct = (
            f"{round(st['hits'] / st['checks'] * 100, 1)}%"
            if st["checks"]
            else "N/A"
        )
        expiry = ""
        if info.get("access_expiry"):
            try:
                d = (datetime.fromisoformat(info["access_expiry"]) - datetime.now()).days
                expiry = f"\n\U0001f4c5 <b>Access Expires:</b> <code>{max(0, d)} days</code>"
            except Exception:
                pass
        text = (
            f"\U0001f4ca <b>Your Statistics</b>\n"
            f"\u2501\u2501\u2501\u2501\u2501\u2501\u2501\u2501\u2501\u2501\n"
            f"\U0001f50d <b>Total Checks:</b> <code>{st['checks']}</code>\n"
            f"\U0001f3af <b>Total Hits:</b>   <code>{st['hits']}</code>\n"
            f"\U0001f4af <b>Hit Rate:</b>     <code>{pct}</code>\n"
            f"\U0001f4b0 <b>Credits Left:</b> <code>{st['credits']}</code>{expiry}"
        )
        await q.edit_message_text(text, reply_markup=_back_kbd(), parse_mode="HTML")
        return

    if data == "settings":
        s = db.get_user_settings(uid)
        text = (
            f"\u2699\ufe0f <b>Settings</b>\n"
            f"\u2501\u2501\u2501\u2501\u2501\u2501\u2501\u2501\u2501\u2501\n"
            f"\U0001f4f6 <b>Threads:</b>   <code>{s['threads']}</code>\n"
            f"\u26a1 <b>Fast Mode:</b> <code>{'ON' if s['fast_mode'] else 'OFF'}</code>"
        )
        kbd = [
            [
                InlineKeyboardButton("\u2796 Threads", callback_data="thr_dec"),
                InlineKeyboardButton(f"\U0001f4f6 {s['threads']}", callback_data="noop"),
                InlineKeyboardButton("\u2795 Threads", callback_data="thr_inc"),
            ],
            [
                InlineKeyboardButton(
                    f"\u26a1 Fast: {'ON \u2705' if s['fast_mode'] else 'OFF \u274c'}",
                    callback_data="toggle_fast",
                )
            ],
            [InlineKeyboardButton("\U0001f519 Back", callback_data="back")],
        ]
        await q.edit_message_text(
            text, reply_markup=InlineKeyboardMarkup(kbd), parse_mode="HTML"
        )
        return

    if data in ("thr_inc", "thr_dec", "toggle_fast"):
        s = db.get_user_settings(uid)
        if data == "thr_inc":
            db.update_settings(uid, threads=min(s["threads"] + 5, config.MAX_THREADS_WITH_PROXY))
        elif data == "thr_dec":
            db.update_settings(uid, threads=max(s["threads"] - 5, 1))
        elif data == "toggle_fast":
            db.update_settings(uid, fast_mode=not s["fast_mode"])
        q.data = "settings"
        await cb_handler(update, context)
        return

    if data == "noop":
        return

    if data == "kw_menu":
        s = db.get_user_settings(uid)
        kws = s["keywords"]
        listing = (
            "\n".join(f"  \u2022 <code>{k}</code>" for k in kws)
            if kws
            else "  <i>None set</i>"
        )
        text = (
            f"\U0001f50d <b>Keywords</b> ({len(kws)} active)\n"
            f"\u2501\u2501\u2501\u2501\u2501\u2501\u2501\u2501\n"
            f"{listing}"
        )
        kbd = [
            [
                InlineKeyboardButton("\u2795 Add", callback_data="kw_add"),
                InlineKeyboardButton("\U0001f5d1\ufe0f Clear", callback_data="kw_clear"),
            ],
            [InlineKeyboardButton("\U0001f519 Back", callback_data="back")],
        ]
        await q.edit_message_text(
            text, reply_markup=InlineKeyboardMarkup(kbd), parse_mode="HTML"
        )
        return

    if data == "kw_add":
        db.update_settings(uid, is_adding_kw=True)
        await q.edit_message_text(
            "\U0001f50d <b>Add Keywords</b>\n"
            "Send keywords (space or newline separated). /skw to stop.",
            reply_markup=InlineKeyboardMarkup(
                [[InlineKeyboardButton("\u23f9 Stop", callback_data="kw_stop")]]
            ),
            parse_mode="HTML",
        )
        return
    if data == "kw_stop":
        db.update_settings(uid, is_adding_kw=False)
        await start(update, context)
        return
    if data == "kw_clear":
        db.update_settings(uid, keywords=[])
        await q.edit_message_text(
            "\u2705 Keywords cleared.", reply_markup=_back_kbd()
        )
        return

    if data == "proxy_menu":
        n_user = len(user_proxies.get(uid, []))
        n_global = len(PROXIES_LIST)
        text = (
            f"\U0001f310 <b>Proxies</b>\n"
            f"\u2501\u2501\u2501\u2501\u2501\u2501\u2501\u2501\n"
            f"\U0001f464 Yours: <code>{n_user}</code>\n"
            f"\U0001f30d Global pool: <code>{n_global}</code>\n\n"
            f"<i>Send a .txt with caption containing 'prox' to load yours.</i>"
        )
        await q.edit_message_text(text, reply_markup=_back_kbd(), parse_mode="HTML")
        return

    if data == "redeem_prompt":
        await q.edit_message_text(
            "\U0001f4b3 Send <code>/redeem KEY</code> to redeem credits.",
            reply_markup=_back_kbd(),
            parse_mode="HTML",
        )
        return

    if data == "help":
        from .start import help_cmd
        await help_cmd(update, context)
        return

    if data == "admin" and db.is_mod(uid):
        active = queue.active_total()
        queued = queue.queued_total()
        text = (
            f"\U0001f6e1\ufe0f <b>Admin Panel</b>\n"
            f"\u2501\u2501\u2501\u2501\u2501\u2501\u2501\u2501\n"
            f"\u26a1 Active: <code>{active}/{config.MAX_CONCURRENT_JOBS}</code>\n"
            f"\u23f3 Queued: <code>{queued}</code>"
        )
        kbd = [
            [
                InlineKeyboardButton(
                    "\U0001f4ce Active Jobs", callback_data="admin_jobs"
                ),
                InlineKeyboardButton("\U0001f4ca Global Stats", callback_data="admin_stats"),
            ],
            [InlineKeyboardButton("\U0001f519 Back", callback_data="back")],
        ]
        await q.edit_message_text(
            text, reply_markup=InlineKeyboardMarkup(kbd), parse_mode="HTML"
        )
        return

    if data == "admin_stats" and db.is_mod(uid):
        gs = db.get_global_stats()
        await q.edit_message_text(
            f"\U0001f4ca <b>Global Stats</b>\n"
            f"\u2501\u2501\u2501\u2501\u2501\u2501\u2501\u2501\n"
            f"Users: <code>{gs['total']}</code>\n"
            f"Checks: <code>{gs['checks']}</code>\n"
            f"Hits: <code>{gs['hits']}</code>",
            reply_markup=InlineKeyboardMarkup(
                [[InlineKeyboardButton("\U0001f519 Back", callback_data="admin")]]
            ),
            parse_mode="HTML",
        )
        return

    if data == "admin_jobs" and db.is_mod(uid):
        actives = queue.active_jobs()
        if not actives:
            jobs_txt = "  None"
        else:
            jobs_txt = "\n".join(
                f"  \u2022 <code>{j.job_id}</code> u={j.user_id} "
                f"({'admin' if j.is_admin else 'vip' if j.is_premium else 'free'})"
                for j in actives
            )
        await q.edit_message_text(
            "\U0001f4ce <b>Active Jobs</b>\n" + jobs_txt,
            reply_markup=InlineKeyboardMarkup(
                [[InlineKeyboardButton("\U0001f519 Back", callback_data="admin")]]
            ),
            parse_mode="HTML",
        )
        return

    if data == "set_combo":
        await start_session(update, context)
        return

    if data == "set_proxy":
        content = pending_files.pop(uid, "")
        formatted = []
        for ln in content.splitlines():
            ln = ln.strip()
            if not ln:
                continue
            f = AkazaChecker().format_proxy(ln)
            if f:
                formatted.append(f)
        user_proxies[uid] = formatted
        await q.edit_message_text(
            f"\u2705 Loaded <code>{len(formatted)}</code> proxies.",
            reply_markup=_back_kbd(),
            parse_mode="HTML",
        )
        return
