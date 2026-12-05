"""📋 «Qatnashaman» board: adding lots, moving them between stages, keeping IT lot reminders in step."""

import json
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import select

from app.db.models import KV, BoardItem, Lot, LotStatus
from app.tenders.board import BoardError
from app.tenders.catalog import KV_PREFIX, CatalogRow
from app.tenders.schemas import LotSummary
from app.tenders.service import TenderService
from tests.test_web import client, csrf, login  # noqa: F401  (fixture)

FUTURE = datetime.now(UTC) + timedelta(days=5)


@pytest.fixture
async def svc(settings, sessionmaker):
    s = TenderService(settings, sessionmaker, {"xarid": object(), "etender": object()}, None)
    async with sessionmaker() as db:
        db.add(Lot(source="etender", external_id="525968", url="https://etender.uzex.uz/lot/525968", title="Portal",
                   start_cost=2e8, currency="UZS", pledge_percent=3, pledge_amount=6e6, deadline_at=FUTURE,
                   status=LotStatus.NOTIFIED))
        row = CatalogRow.from_summary(LotSummary(source="xarid", external_id="153457", url="https://xarid.uzex.uz/x",
                                                 title="Посуда одноразовая", deadline_at=FUTURE, start_cost=5e7),
                                      "goods")
        db.add(KV(key=KV_PREFIX + "xarid", value={"at": FUTURE.isoformat(), "rows": [row.to_json()]}))
        await db.commit()
    return s


async def lot(sessionmaker, ext) -> Lot:
    async with sessionmaker() as s:
        return await s.scalar(select(Lot).where(Lot.external_id == ext))


async def test_it_lot_on_board_turns_reminders_on_and_off(svc, sessionmaker):
    item, created = await svc.board.add("https://etender.uzex.uz/lot/525968")
    assert created and item.stage == "plan" and item.title == "Portal"
    assert item.entry_money == "zakalat 3% = 6 000 000 so'm"
    assert (await lot(sessionmaker, "525968")).status == LotStatus.BIDDING
    again, created = await svc.board.add("etender-525968")
    assert not created and again.id == item.id
    await svc.board.set_stage(item.id, "docs")
    assert (await lot(sessionmaker, "525968")).status == LotStatus.BIDDING
    await svc.board.set_stage(item.id, "dropped")
    assert (await lot(sessionmaker, "525968")).status == LotStatus.NOTIFIED
    with pytest.raises(BoardError):
        await svc.board.set_stage(item.id, "nonsense")


async def test_telegram_bid_puts_lot_on_board(svc, sessionmaker):
    db_lot = await lot(sessionmaker, "525968")
    await svc.mark(db_lot.id, LotStatus.BIDDING)
    item = await svc.board.find("etender", "525968")
    assert item is not None and item.stage == "plan"
    await svc.mark(db_lot.id, LotStatus.NOTIFIED)  # «Qatnashmaymiz»
    assert (await svc.board.find("etender", "525968")).stage == "dropped"
    await svc.mark(db_lot.id, LotStatus.BIDDING)  # changed my mind
    assert (await svc.board.find("etender", "525968")).stage == "plan"


async def test_goods_lot_from_listing(svc):
    item, created = await svc.board.add("xarid-153457")
    assert created and item.title == "Посуда одноразовая" and item.start_cost == 5e7
    assert [i.external_id for i in await svc.board.items()] == ["153457"]
    with pytest.raises(BoardError):
        await svc.board.add("https://example.com/lot/1")


async def test_board_page_and_drag_drop(client):  # noqa: F811
    await login(client)
    token = await csrf(client, "/tender/board")
    r = await client.post("/tender/board/add", data={"csrf": token, "ref": "https://etender.uzex.uz/lot/525968"},
                          allow_redirects=False)
    assert r.status == 303
    html = await (await client.get("/tender/board")).text()
    assert 'class="kanban"' in html and 'data-stage="submitted"' in html and "&lt;script&gt;" in html
    assert html.count('class="kcard"') == 1
    item_id = int(html.split('data-id="')[1].split('"')[0])
    r = await client.post(f"/tender/board/{item_id}/stage", data={"csrf": token, "stage": "submitted"},
                          headers={"X-Requested-With": "fetch"})
    assert r.status == 200 and json.loads(await r.text())["stage"] == "submitted"
    r = await client.post(f"/tender/board/{item_id}/note", data={"csrf": token, "note": "Bank kafolati"},
                          allow_redirects=False)
    assert r.status == 303
    html = await (await client.get("/tender/board")).text()
    assert "Bank kafolati" in html and 'value="submitted" selected' in html
    lot_html = await (await client.get("/tender/lot/1")).text()
    assert "Ariza topshirildi" in lot_html  # the lot page shows where the lot is on the board
    r = await client.post(f"/tender/board/{item_id}/stage", data={"csrf": "bad", "stage": "won"})
    assert r.status == 403
    r = await client.post(f"/tender/board/{item_id}/remove", data={"csrf": token}, allow_redirects=False)
    assert r.status == 303
    html = await (await client.get("/tender/board")).text()
    assert 'class="kcard"' not in html


async def test_lots_on_board_leave_the_lot_lists(svc, sessionmaker):
    assert [lot.external_id for lot in await svc.open_lots()] == ["525968"]
    item, _ = await svc.board.add("etender-525968")
    await svc.board.add("xarid-153457")
    assert await svc.open_lots() == []  # «Qatnashyapmiz»: only on the board
    assert await svc.board.taken() == {("etender", "525968"), ("xarid", "153457")}
    await svc.board.set_stage(item.id, "dropped")  # not taking part after all: back in the list
    assert [lot.external_id for lot in await svc.open_lots()] == ["525968"]


async def test_lot_list_page_hides_board_lots(client):  # noqa: F811
    await login(client)
    assert "525968" in await (await client.get("/tender/lots")).text()
    token = await csrf(client, "/tender/board")
    await client.post("/tender/board/add", data={"csrf": token, "ref": "etender-525968"}, allow_redirects=False)
    html = await (await client.get("/tender/lots")).text()
    assert "/lot/1\"" not in html and "525968" not in html.split('class="stats"')[1]
    r = await client.get("/tender/lots?s=bidding", allow_redirects=False)
    assert r.status == 303 and r.headers["Location"].endswith("/board")


class FakeXarid:
    def __init__(self):
        self.raw = {"statusId": 2, "statusName": "Опубликован"}

    async def get_lot(self, external_id):
        from app.tenders.schemas import LotRecord

        return LotRecord(source="xarid", external_id=external_id, url="https://xarid.uzex.uz/x", title="Portal",
                         platform_status=self.raw["statusName"], is_open=self.raw["statusId"] == 2, raw=self.raw)


class Msgs:
    def __init__(self):
        self.sent = []

    async def send(self, text, reply_markup=None, **kw):
        self.sent.append(text)


async def test_result_check_moves_card_and_tells_telegram(settings, sessionmaker):
    settings.company.stir = "313148772"
    site, msgs = FakeXarid(), Msgs()
    svc = TenderService(settings, sessionmaker, {"xarid": site}, msgs)
    async with sessionmaker() as db:
        row = CatalogRow.from_summary(LotSummary(source="xarid", external_id="153735", url="https://xarid.uzex.uz/x",
                                                 title="Uychi portal", deadline_at=FUTURE, start_cost=49455000),
                                      "it")
        db.add(KV(key=KV_PREFIX + "xarid", value={"at": FUTURE.isoformat(), "rows": [row.to_json()]}))
        await db.commit()
    item, _ = await svc.board.add("xarid-153735")
    await svc.board.set_stage(item.id, "submitted")
    assert await svc.board.check_results(FUTURE - timedelta(days=1)) == []  # deadline not passed: no visit
    after = FUTURE + timedelta(hours=2)
    assert await svc.board.check_results(after) == []  # still «Опубликован»: nothing to say
    assert await svc.board.check_results(after + timedelta(minutes=10)) == []  # checked an hour ago: wait
    site.raw = {"statusId": 5, "statusName": "Завершен", "providerName": "QUTLIYA MChJ",
                "providerInn": "313148772", "dealCost": 44010000.0}
    got = await svc.board.check_results(after + timedelta(hours=2))
    assert len(got) == 1 and "Yutdik" in msgs.sent[-1] and "44 010 000" in msgs.sent[-1]
    item = await svc.board.get(item.id)
    assert item.stage == "won" and "biz" in item.result
    assert await svc.board.check_results(after + timedelta(hours=4)) == []  # final stage: no more checks


async def test_result_check_other_winner(settings, sessionmaker):
    settings.company.stir = "313148772"
    site, msgs = FakeXarid(), Msgs()
    site.raw = {"statusId": 5, "statusName": "Завершен", "providerName": "Boshqa MChJ", "providerInn": "301234567",
                "dealCost": 40000000.0}
    svc = TenderService(settings, sessionmaker, {"xarid": site}, msgs)
    item, _ = await svc.board.add("xarid-153735")  # not in any listing: read from the site
    async with sessionmaker() as db:
        row = await db.get(BoardItem, item.id)
        row.stage, row.deadline_at = "submitted", FUTURE - timedelta(days=10)
        await db.commit()
    await svc.board.check_results()
    item = await svc.board.get(item.id)
    assert item.stage == "lost" and "Boshqa MChJ" in item.result and "Yutqazdik" in msgs.sent[-1]
