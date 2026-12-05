"""🧹 Keep the server phone's memory free: the bot, Chrome and Android share ~3.6 GB, and when it runs short the
site gets slow (swap). Every half hour, while nothing is using the phone:

* Chrome: every tab but the newest one is closed (DevTools /json/close). The bot opens its pages in a tab of
  its own and logins live in cookies, so nothing is lost; a closed tab is still in Chrome's «Recent tabs».
* Android: `am kill-all` ends background apps that are only cached (Facebook, Settings, Messages left open …).
  Apps with a running service (Termux with the bot, Tailscale, Chrome) are not touched, and nothing is
  force-stopped, so calls, SMS and notifications keep working.
"""

from __future__ import annotations

import asyncio
import logging
import re

import aiohttp

from app.phone.device import PHONE_LOCK, Phone

log = logging.getLogger(__name__)

KEEP_TABS = 1
WAIT_S = 20 * 60  # the scan uses the phone every 30 minutes too: wait for it instead of skipping


async def _mem_available_mb(phone: Phone) -> int | None:
    try:
        out = await phone.adb("shell", "cat", "/proc/meminfo", timeout=15)
    except Exception:
        return None
    m = re.search(r"MemAvailable:\s+(\d+)", out)
    return int(m.group(1)) // 1024 if m else None


async def close_extra_tabs(phone: Phone, keep: int = KEEP_TABS) -> int:
    """Close Chrome tabs past the `keep` newest (DevTools lists the most recently used first)."""
    base = f"http://127.0.0.1:{phone.port}"
    closed = 0
    async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=10)) as http:
        pages = await phone._targets(http)
        for t in pages[keep:]:
            async with http.get(f"{base}/json/close/{t['id']}") as r:
                closed += r.status == 200
    return closed


async def tidy(phone: Phone, wait_s: float = WAIT_S) -> dict | None:
    """One clean-up, between two uses of the phone (a bid or a page visit holds PHONE_LOCK); None when the phone
    stayed busy for `wait_s` or is unreachable."""
    try:
        await asyncio.wait_for(PHONE_LOCK.acquire(), wait_s)
    except TimeoutError:
        log.info("phone.tidy_skipped", extra={"why": "busy"})
        return None
    try:
        try:
            await phone._pick()
        except Exception:
            return None
        if phone.serial is None:  # adb not connected: the next page visit reconnects, not the tidy-up
            return None
        if not await phone._cdp_alive():
            try:  # the forward is lost after adb reconnects; never start Chrome just to tidy it
                await phone.adb("forward", f"tcp:{phone.port}", "localabstract:chrome_devtools_remote", timeout=15)
            except Exception:
                return None
        before = await _mem_available_mb(phone)
        tabs = 0
        if await phone._cdp_alive():
            try:
                tabs = await close_extra_tabs(phone)
            except Exception as e:
                log.warning("phone.tidy_tabs_failed", extra={"err": str(e)[:200]})
        try:
            await phone.adb("shell", "am", "kill-all", timeout=20)
        except Exception as e:
            log.warning("phone.tidy_kill_failed", extra={"err": str(e)[:200]})
        after = await _mem_available_mb(phone)
    finally:
        PHONE_LOCK.release()
    stats = {"tabs_closed": tabs, "mem_before_mb": before, "mem_after_mb": after}
    log.info("phone.tidy", extra=stats)
    return stats
