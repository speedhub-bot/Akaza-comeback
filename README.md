# Akaza Comeback Bot

Microsoft / Xbox combo validator with capture pipeline (PSN, Steam,
Supercell, TikTok, IMAP scan).  Runs on python-telegram-bot.

## Layout

```
akaza/
├── bot.py                    entrypoint (Application setup + handler registration)
├── config.py                 env-driven config (token, tier caps, dirs)
├── core/
│   ├── database.py           SQLite users / settings / results / keys
│   ├── queue.py              JobQueue with per-tier concurrency + cancel
│   └── ui.py                 keyboards / badges / edit-or-reply
├── services/
│   ├── checker.py            AkazaChecker (flux + p7 + hit + meow integration)
│   ├── proxy.py              proxy validator + global pool
│   └── runner.py             coroutine factory the queue executes per job
└── handlers/
    ├── start.py              /start, /help
    ├── combo.py              text / document → submit job to queue
    ├── commands.py           /threads, /fastmode, /addkw, /redeem, /cancel, …
    ├── admin.py              !!cmd handlers (grant, ban, broadcast, killjob, …)
    └── callbacks.py          inline-button router (settings, kw, proxy, admin)

# References (untouched, kept for parity)
flux.py, hit.py, p7.py, meow_LINUX.py
```

## Tiers

| Tier     | Concurrent jobs | Combo size cap | Credits     |
|----------|-----------------|----------------|-------------|
| Free     | 1               | 5 000 lines    | per credit  |
| Premium  | 2               | 50 000 lines   | per credit  |
| Admin    | unlimited       | unlimited      | unlimited   |

Overall the bot caps total active jobs at `MAX_CONCURRENT_JOBS` (default 4).
Admin > Premium > Free in priority order.

## Cancel

Every running job's status message has a ❌ Cancel button.  Pressing it
flips the job's `cancel_flag` — the worker checks the flag every loop
and stops cleanly.  `/cancel <job_id>` works too.  Admins can cancel
anyone's job with `!!killjob <id>`.

## Run

```
pip install -r requirements.txt
BOT_TOKEN=… ADMIN_ID=… python -m akaza.bot
```

Optional env vars: `MAX_CONCURRENT_JOBS`, `FREE_MAX_ACTIVE_JOBS`,
`VIP_MAX_ACTIVE_JOBS`, `FREE_MAX_COMBO_LINES`, `VIP_MAX_COMBO_LINES`,
`MAX_THREADS_WITH_PROXY`, `MAX_EXECUTOR_WORKERS`, `DASHBOARD_REFRESH_SEC`.
