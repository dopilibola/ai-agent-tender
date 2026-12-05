from datetime import UTC, datetime, timedelta

import pytest
from aiohttp.test_utils import TestClient, TestServer
from pydantic import SecretStr

from app.db.models import KV
from app.tenders.catalog import classify
from app.tenders.disposables import is_disposable, items_match, title_matches
from app.tenders.filters import KeywordFilter
from app.tenders.prices import KV_ITEMS, PriceWatch
from app.tenders.schemas import LotSummary
from app.tenders.service import TenderService
from app.web.server import build_app
from tests.test_web import PASSWORD, Sender, login


@pytest.mark.parametrize("name", [
    "Bir martalik idishlar", "Бир марталик идиш-товоқлар харид қилиш", "Одноразовая посуда", "Стакан бумажный одноразовый 250 мл",
    "Bir martalik plastik qoshiq va vilkalar yetkazib berish", "Набор одноразовой посуды", "Odnorazoviy idishlar",
    "Контейнер одноразовый для еды", "Qog‘oz stakan", "Стаканчики бумажные", "Bir marta ishlatiladigan stakan",
    "Вилка столовая пластиковая одноразовая", "Ланч-бокс"])
def test_matches(name):
    assert is_disposable(name)


@pytest.mark.parametrize("name", [
    "ошхона жиҳозлари ва идиш-товоқларини етказиб бериш", "Посуда столовая из фарфора", "Одноразовые перчатки",
    "Konditsionerlash tizimlarini bir martalik profilaktika qilish", "Контейнер одноразовый для сбора мочи",
    "Чашка Петри одноразовая", "Шприц одноразовый", "Нож хирургический одноразовый", "Ножницы одноразовые",
    "Bosim ostida ishlovchi idishlar", "Бир марталик тиббий идишлар", "Вилка электрическая", "Ofis qog'ozi A4"])
def test_rejects(name):
    assert not is_disposable(name)


def test_services_are_not_sales(settings):
    assert not title_matches("Bir martalik idishlarda keytring xizmati")
    row = LotSummary(source="etender", external_id="1", url="u", title="Одноразовая посуда для проведения мероприятия")
    assert classify(row, KeywordFilter(settings.config.tenders)) == "goods"


def test_items_share():
    cup = {"n": "Стакан одноразовый", "q": 1000, "p": 500}
    assert items_match([cup]) == ["Стакан одноразовый"]
    assert items_match([cup, {"n": "Бумага А4", "q": 100, "p": 60000}]) == []  # a mixed lot
    assert items_match([{"n": "Посуда столовая", "q": 1, "p": 1}], "Тип: одноразовая")
    assert items_match([]) == []


class FakeSource:
    def __init__(self, name):
        self.name = self.title = name


async def test_site_and_telegram(settings, sessionmaker):
    sender = Sender()
    svc = TenderService(settings, sessionmaker, {"etender": FakeSource("etender"), "xarid": FakeSource("xarid")}, sender)
    svc.prices = PriceWatch(settings, sessionmaker, svc)
    now = datetime.now(UTC)
    kw = {"deadline_at": now + timedelta(days=5), "start_cost": 5e7}

    def et(i, t, **k):
        return LotSummary(source="etender", external_id=i, url=f"https://x.uz/{i}", title=t, **{**kw, **k})

    def xa(i, t):
        return LotSummary(source="xarid", external_id=i, url=f"https://x.uz/{i}", title=t, title_is_category=True, **kw)

    await svc._save_catalog("etender", [et("11", "Bir martalik idishlar yetkazib berish"), et("12", "Ofis stoli"),
                                        et("13", "Одноразовая посуда", deadline_at=now - timedelta(days=1))], now)
    await svc._save_catalog("xarid", [xa("21", "Бумага и изделия из бумаги"), xa("22", "Бумага и изделия из бумаги")], now)
    assert await svc.notify_dishes(now) == 1
    async with sessionmaker() as s:
        s.add(KV(key=KV_ITEMS + "xarid-21", value={"cur": "UZS", "d": {"title": "t"}, "items": [
            {"n": "Стакан <бумажный> одноразовый", "q": 10, "p": 100}]}))
        s.add(KV(key=KV_ITEMS + "xarid-22", value={"cur": "UZS", "d": {"title": "t"}, "items": [
            {"n": "Бумага А4", "q": 10, "p": 100}]}))
        await s.commit()
    svc.prices._gen += 1
    svc.prices._mem.clear()  # rows written straight to the database, past PriceWatch
    assert await svc.notify_dishes(now) == 1
    assert await svc.notify_dishes(now) == 0  # once per lot
    assert {r.id for r in await svc.dish_lots(now)} == {"etender-11", "xarid-21"}

    settings.secrets.web_admin_password = SecretStr(PASSWORD)
    client = TestClient(TestServer(build_app(settings, sessionmaker, tenders=svc, freelance=None)))
    await client.start_server()
    try:
        await login(client)
        r = await client.get("/tender/all?k=dish")
        text = await r.text()
        assert r.status == 200 and "Bir martalik idishlar yetkazib berish" in text
        assert "Стакан &lt;бумажный&gt; одноразовый" in text and "Ofis stoli" not in text
        assert "Ofis stoli" in await (await client.get("/tender/all")).text()
        assert (await client.get("/tender/all.xlsx?k=dish")).status == 200
    finally:
        await client.close()


def test_every_phrase_passes_the_quick_check():
    from app.tenders import disposables as dz
    from app.tenders.filters import normalize

    for phrase in dz._PHRASES:
        assert any(k in normalize(phrase) for k in dz._PHRASE_KEYS), phrase
