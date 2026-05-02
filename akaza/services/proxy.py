"""Proxy helpers — load resi pool, validate, format strings."""

from __future__ import annotations

import concurrent.futures
import logging
from typing import List

import requests

from .. import config
from .checker import AkazaChecker

logger = logging.getLogger(__name__)


def load_global_proxies(path: str = config.PROXY_FILE) -> List[str]:
    """Load the on-disk resi proxy file (one raw line per proxy)."""
    try:
        with open(path, "r", encoding="utf-8") as fh:
            return [ln.strip() for ln in fh if ln.strip()]
    except FileNotFoundError:
        return []
    except Exception as exc:  # pragma: no cover - defensive
        logger.error("could not load %s: %s", path, exc)
        return []


def _test_single_proxy(raw: str, timeout: int = 8) -> bool:
    """Return True iff ``raw`` can reach login.live.com within timeout."""
    try:
        checker = AkazaChecker.__new__(AkazaChecker)
        checker.session = requests.Session()
        checker.session.verify = False
        formatted = AkazaChecker.format_proxy(checker, raw)
        if not formatted:
            return False
        checker.session.proxies = {"http": formatted, "https": formatted}
        checker.session.headers.update(
            {
                "User-Agent": (
                    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                    "AppleWebKit/537.36"
                )
            }
        )
        r = checker.session.get(
            "https://login.live.com/",
            timeout=timeout,
            allow_redirects=False,
            verify=False,
        )
        return r.status_code in (200, 301, 302)
    except Exception:
        return False


def validate_proxies_batch(
    proxies: list[str], workers: int = 80, timeout: int = 8
) -> list[str]:
    """Filter ``proxies`` to only those that respond, in parallel."""
    if not proxies:
        return []
    alive: list[str] = []
    with concurrent.futures.ThreadPoolExecutor(max_workers=workers) as ex:
        futures = {ex.submit(_test_single_proxy, p, timeout): p for p in proxies}
        for fut in concurrent.futures.as_completed(futures):
            try:
                if fut.result():
                    alive.append(futures[fut])
            except Exception:
                pass
    return alive


# Singleton-loaded global pool — handlers may import and mutate.
PROXIES_LIST: list[str] = load_global_proxies()
