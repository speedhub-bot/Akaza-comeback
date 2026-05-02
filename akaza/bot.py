"""Akaza bot — entry point.

Boots the python-telegram-bot Application, registers all handlers,
starts the in-process JobQueue, then runs polling.

Run with:
    python -m akaza.bot
"""

from __future__ import annotations

import asyncio
import logging

from telegram import Update
from telegram.ext import (
    Application,
    CallbackQueryHandler,
    CommandHandler,
    ContextTypes,
    MessageHandler,
    filters,
)

from . import config
from .core.database import db
from .core.queue import queue
from .handlers import combo as combo_h
from .handlers.admin import admin_cmd_handler, cmd_checkproxies
from .handlers.callbacks import cb_handler
from .handlers.commands import (
    cmd_addkw,
    cmd_cancel,
    cmd_check,
    cmd_ckw,
    cmd_fastmode,
    cmd_keywords,
    cmd_redeem,
    cmd_skw,
    cmd_threads,
)
from .handlers.start import help_cmd, start

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)-7s | %(name)s | %(message)s",
)
logger = logging.getLogger("akaza")


async def _post_init(app: Application) -> None:
    """Boot the queue once the asyncio loop is up."""
    queue.start()
    logger.info(
        "JobQueue online (overall=%d, free=%d, vip=%d, admin=∞)",
        config.MAX_CONCURRENT_JOBS,
        config.FREE_MAX_ACTIVE_JOBS,
        config.VIP_MAX_ACTIVE_JOBS,
    )


def main() -> None:
    db.init_db()

    app = (
        Application.builder()
        .token(config.BOT_TOKEN)
        .concurrent_updates(256)
        .post_init(_post_init)
        .build()
    )

    # ── Slash commands ───────────────────────────────────────────────────
    app.add_handler(CommandHandler("start", start))
    app.add_handler(CommandHandler("help", help_cmd))
    app.add_handler(CommandHandler("threads", cmd_threads))
    app.add_handler(CommandHandler("fastmode", cmd_fastmode))
    app.add_handler(CommandHandler("addkw", cmd_addkw))
    app.add_handler(CommandHandler("skw", cmd_skw))
    app.add_handler(CommandHandler("ckw", cmd_ckw))
    app.add_handler(CommandHandler("keywords", cmd_keywords))
    app.add_handler(CommandHandler("check", cmd_check))
    app.add_handler(CommandHandler("redeem", cmd_redeem))
    app.add_handler(CommandHandler("cancel", cmd_cancel))
    app.add_handler(CommandHandler("checkproxies", cmd_checkproxies))

    # ── Inline callbacks ─────────────────────────────────────────────────
    app.add_handler(CallbackQueryHandler(cb_handler))

    # ── Admin '!!cmd' messages ───────────────────────────────────────────
    app.add_handler(
        MessageHandler(filters.TEXT & filters.Regex(r"^!!"), admin_cmd_handler)
    )

    # ── Document uploads (combo / proxy txt) ─────────────────────────────
    app.add_handler(MessageHandler(filters.Document.ALL, combo_h.handle_document))

    # ── Pasted email:pass combos ────────────────────────────────────────
    app.add_handler(
        MessageHandler(
            filters.TEXT & ~filters.COMMAND & filters.Regex(r"[^!].+:.+"),
            lambda u, c: combo_h.start_session(u, c),
        )
    )

    # ── Free-form text (keyword mode) ───────────────────────────────────
    app.add_handler(
        MessageHandler(filters.TEXT & ~filters.COMMAND, combo_h.handle_text)
    )

    logger.info("Akaza bot polling\u2026")
    app.run_polling(drop_pending_updates=True, allowed_updates=Update.ALL_TYPES)


if __name__ == "__main__":
    main()
