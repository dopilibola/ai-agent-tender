"""🧹 Phone tidy-up: extra Chrome tabs closed, cached apps ended, never while the phone is in use."""

import asyncio

from aiohttp import web
from aiohttp.test_utils import TestServer

from app.phone import tidy as tidy_mod
from app.phone.device import PHONE_LOCK


class FakePhone:
    def __init__(self, port):
        self.port, self.serial, self.calls = port, None, []

    async def _pick(self):
        self.serial = "127.0.0.1:5555"

    async def _cdp_alive(self):
        return True

    async def _targets(self, http):
        async with http.get(f"http://127.0.0.1:{self.port}/json/list") as r:
            return [t for t in await r.json() if t.get("type") == "page"]

    async def adb(self, *args, **kw):
        self.calls.append(args)
        return "MemAvailable:     712620 kB\n" if "meminfo" in " ".join(args) else ""


async def test_closes_all_tabs_but_newest_and_kills_cached_apps():
    closed = []
    tabs = [{"id": str(i), "type": "page", "url": f"https://x/{i}"} for i in range(4)] + [{"id": "sw", "type": "worker"}]

    async def lst(_):
        return web.json_response([t for t in tabs if t["id"] not in closed])

    async def close(req):
        closed.append(req.match_info["id"])
        return web.Response(text="Target is closing")

    app = web.Application()
    app.router.add_get("/json/list", lst)
    app.router.add_get("/json/close/{id}", close)
    async with TestServer(app) as srv:
        phone = FakePhone(srv.port)
        stats = await tidy_mod.tidy(phone)
        assert closed == ["1", "2", "3"] and stats["tabs_closed"] == 3 and stats["mem_after_mb"] == 695
        assert ("shell", "am", "kill-all") in phone.calls
        closed.clear()
        async with PHONE_LOCK:  # a bid / page visit is running: wait for it, then tidy
            assert await tidy_mod.tidy(phone, wait_s=0.05) is None
            task = asyncio.create_task(tidy_mod.tidy(phone))
            await asyncio.sleep(0.05)
            assert not task.done() and closed == []
        assert (await task)["tabs_closed"] == 3
