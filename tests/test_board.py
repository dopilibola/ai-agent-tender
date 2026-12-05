"""📋 «Qatnashaman» board: adding lots, moving them between stages, keeping IT lot reminders in step."""

import json
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import select

from app.db.models import KV, Lot, LotStatus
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
