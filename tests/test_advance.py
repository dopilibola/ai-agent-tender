"""The advance is shown exactly: the site's sum to the so'm and its share to 2 decimals; never guessed."""

from app.db.models import Lot
from app.tenders import cards
from app.tenders.sources import hayotbirja as hb
from app.tenders.sources import xarid


def test_money_and_pct_text():
    assert cards.money_exact(150_001_200.0) == "150 001 200 so'm"
    assert cards.money_exact(41_620_870.2) == "41 620 870,20 so'm"
    assert cards.money_exact(1200, "USD") == "1 200 USD"
    assert cards.pct_text(30.0) == "30%"
    assert cards.pct_text(150_001_200 / 152_617_500 * 100) == "98,29%"


def test_advance_text_never_guesses():
    assert cards.advance_text(None, None, source="xarid_tanlov").startswith("lot hujjatlarida")
    assert cards.advance_text(None, None, source="xarid_auction") == "auksion sahifasida ko'rsatilmaydi"
    assert cards.advance_text(None, None, source="etender") == "noma'lum"
    assert cards.advance_text(0, 0) == "yo'q"
    assert cards.advance_text(15, 648_000_000) == "15% = 648 000 000 so'm"


def test_xarid_keeps_the_sites_sum():
    d = {"id": 152930, "startCost": 152_617_500.0, "advanceCost": 150_001_200.0, "advanceTerm": 5,
         "statusId": 2, "details": [], "files": []}
    rec = xarid.parse_lot(d)
    assert rec.advance_amount == 150_001_200.0
    lot = Lot(source="xarid", external_id="152930", start_cost=rec.start_cost, currency="UZS",
              advance_percent=rec.advance_percent)
    assert cards.lot_advance(lot) == "98,29% = 150 001 200 so'm"


def test_hayotbirja_sum_of_advance_column():
    text = "\n".join([
        "Етказиб бериш жадвали", "ЙИЛ\tОЙ\tСОНИ\tАВАНС", "2026\tНоябр\t45 250.00 кг\t74 662 500.00 UZS",
        "Позиция #2", "ЙИЛ\tОЙ\tСОНИ\tАВАНС", "2026\tНоябр\t13 575.00 кг\t59 730 000.00 UZS", "Контактлар"])
    assert hb.advance_sum(text) == 134_392_500.0
    pct = hb.advance_pct(text, 447_975_000.0)
    lot = Lot(source="hayotbirja", external_id="1", start_cost=447_975_000.0, currency="UZS", advance_percent=pct)
    assert cards.lot_advance(lot) == "30% = 134 392 500 so'm"
    assert hb.advance_pct(text, 1_000.0) is None  # more than the price: a misread, not an advance


def test_entry_money_to_the_som():
    assert cards.entry_money(3.0, 3_000_000, 150_000) == (
        "zakalat 3% = 3 000 000 so'm + birja komissiyasi 150 000 so'm gacha → jami 3 150 000 so'm gacha")
    assert cards.entry_money(1.0, 17_350_123.5) == "zakalat 1% = 17 350 123,50 so'm"
    assert cards.entry_money(0, 0) == "kerak emas (zakalat yo'q)"
    assert cards.entry_money(None, None, 6_160_000, unknown=True) == (
        "zakalat noma'lum (saytda tekshiring) + birja komissiyasi 6 160 000 so'm gacha")
    lot = Lot(source="hayotbirja", external_id="1", start_cost=100e6, currency="UZS",
              pledge_percent=3.0, pledge_amount=3e6)
    assert cards.lot_entry_money(lot).endswith("jami 3 150 000 so'm gacha")
