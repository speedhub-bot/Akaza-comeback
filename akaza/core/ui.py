"""Common UI helpers — keyboards, badges, edit-or-reply."""

from __future__ import annotations

from typing import Iterable

from telegram import InlineKeyboardButton, InlineKeyboardMarkup, Update

from .. import config


def back_btn() -> list[list[InlineKeyboardButton]]:
    return [[InlineKeyboardButton("\U0001f519 Back", callback_data="back")]]


def cancel_btn(job_id: str) -> list[list[InlineKeyboardButton]]:
    return [[InlineKeyboardButton("\u274c Cancel", callback_data=f"cancel_{job_id}")]]


def tier_badge(uid: int, credits: int, has_access: bool, is_mod: bool) -> str:
    if uid == config.ADMIN_ID:
        return "\U0001f451 ADMIN"
    if is_mod:
        return "\U0001f527 MOD"
    if has_access:
        return "\U0001f48e PREMIUM"
    if credits > 0:
        return "\U0001f535 ACTIVE"
    return "\u26aa FREE"


async def edit_or_reply(
    update: Update,
    text: str,
    keyboard: Iterable[Iterable[InlineKeyboardButton]] | None = None,
    parse_mode: str = "HTML",
):
    markup = InlineKeyboardMarkup(list(keyboard)) if keyboard else None
    if update.callback_query:
        try:
            return await update.callback_query.edit_message_text(
                text, reply_markup=markup, parse_mode=parse_mode
            )
        except Exception:
            return await update.callback_query.message.reply_text(  # type: ignore[union-attr]
                text, reply_markup=markup, parse_mode=parse_mode
            )
    if update.message:
        return await update.message.reply_text(
            text, reply_markup=markup, parse_mode=parse_mode
        )
    return None
