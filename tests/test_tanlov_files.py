"""xarid tanlov attachments through the phone, and the 30-day removal of downloaded lot files."""

import asyncio
import base64
import contextlib
import json
import os
import time
from pathlib import Path

import pytest

from app.tenders.file_cleanup import purge_old_lot_files
from app.tenders.http import FileTooLarge
from app.tenders.sources import xarid_tanlov as xt

FIX = Path(__file__).parent / "fixtures"


def lot() -> dict:
    return json.loads((FIX / "xarid_tanlov/lot.json").read_text(encoding="utf-8"))


def test_tanlov_card_lists_files():
    rec = xt.parse_lot(lot())
    assert len(rec.files) == 1
    f = rec.files[0]
    assert f.name == "Andijonxaridhujjati16.11.26y..pdf" and f.ext == "pdf" and f.kind == "additional"
    assert f.path == "25566/0/files/user-files/2026/11/23/9227b8e8-bca1-4811-b340-e0920f9bc758.pdf"


def test_tz_name_is_tz_kind():
    d = lot()
    d["js_files"] = [{**d["js_files"][0], "custom_name": "Техничискийзадание.pdf"}]
    assert xt.parse_lot(d).files[0].kind == "tz"


class FakeTab:
    def __init__(self, result: dict, b64: str = ""):
        self.result, self.b64, self.calls = result, b64, []

    async def eval(self, js: str):
        self.calls.append(js)
        if js.startswith("window.__xf_b64.slice("):
            a, b = map(int, js[len("window.__xf_b64.slice("):-1].split(", "))
            return self.b64[a:b]
        if "FileReader" in js:
            return self.result
        return None


class FakeBrowser:
    def __init__(self, tab: FakeTab, ready=True):
        self.tab, self.ready, self.urls = tab, ready, []

    @contextlib.asynccontextmanager
    async def page(self, url):
        self.urls.append(url)
        yield self.tab

    async def wait_for(self, tab, js, *, limit_s=None):
        return self.ready


def test_download_takes_the_pages_own_file(tmp_path, monkeypatch):
    monkeypatch.setattr(xt, "CHUNK", 7)  # several chunks
    data = b"%PDF-1.7 test file" * 5
    b64 = base64.b64encode(data).decode()
    tab = FakeTab({"size": len(data), "type": "application/pdf", "len": len(b64)}, b64)
    browser = FakeBrowser(tab)
    src = xt.XaridTanlovSource(browser=browser)
    f = xt.parse_lot(lot()).files[0]
    dest = tmp_path / "lot" / "additional.pdf"
    n = asyncio.run(src.download(f, dest, max_bytes=10_000))
    assert n == len(data) and dest.read_bytes() == data
    assert browser.urls == [xt.lot_url("25566")]
    assert '"Andijonxaridhujjati16.11.26y..pdf"' in tab.calls[0]


def test_download_too_big_and_without_phone(tmp_path):
    tab = FakeTab({"err": "too_big", "size": 99})
    src = xt.XaridTanlovSource(browser=FakeBrowser(tab))
    f = xt.parse_lot(lot()).files[0]
    with pytest.raises(FileTooLarge):
        asyncio.run(src.download(f, tmp_path / "x.pdf", max_bytes=10))
    with pytest.raises(RuntimeError, match="telefon"):
        asyncio.run(xt.XaridTanlovSource().download(f, tmp_path / "x.pdf", max_bytes=10))
    assert not (tmp_path / "x.pdf").exists()


def test_purge_removes_only_old_folders(tmp_path):
    lots, chat = tmp_path / "lots", tmp_path / "lot_chat"
    old, fresh, mixed = lots / "old", lots / "fresh", chat / "xarid_tanlov-1"
    for d in (old, fresh, mixed / "x"):
        d.mkdir(parents=True)
    (old / "tz.pdf").write_bytes(b"a" * 2048)
    (fresh / "tz.pdf").write_bytes(b"b")
    (mixed / "x" / "new.txt").write_bytes(b"c")
    (mixed / "old.pdf").write_bytes(b"d")
    now = time.time()
    month = now - 31 * 86400
    for p in (old, old / "tz.pdf", mixed, mixed / "old.pdf", mixed / "x"):
        os.utime(p, (month, month))
    res = purge_old_lot_files([lots, chat, tmp_path / "missing"], keep_days=30, now=now)
    assert res["removed"] == 1 and not old.exists()
    assert fresh.exists() and mixed.exists()  # one recent file keeps the whole lot folder
