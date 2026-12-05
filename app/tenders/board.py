"""📋 «Qatnashaman» board: the lots I take part in and the stage each one is at (like a CRM pipeline).

A lot gets here from its page («Qatnashaman» button), from a pasted lot link of any of the five sites, or from
«📌 Qatnashamiz» in Telegram. Its facts (name, price, deadline, kiritiladigan pul, avans) are copied in when it is
added, so the card stays after the lot leaves the site's listings. For an IT lot the bot keeps in its database,
being on the board also turns its reminders on (status «qatnashyapmiz»); dropping it turns them off.
"""

from __future__ import annotations

import asyncio
import logging
from dataclasses import dataclass
from datetime import datetime

from sqlalchemy import func, select

from app.db.models import BoardItem, Lot, LotStatus
from app.tenders import cards
from app.tenders.timeutil import as_utc, now_utc

log = logging.getLogger(__name__)

FETCH_TIMEOUT_S = 90  # a lot that is in no listing is read from its site (phone sources are slow)


@dataclass(frozen=True)
class Stage:
    key: str
    label: str
    hint: str
    done: bool = False  # a final stage: no deadline warnings, reminders off


STAGES: tuple[Stage, ...] = (
    Stage("plan", "📋 Qatnashaman", "Qatnashishga qaror qildim"),
    Stage("docs", "📝 Hujjat tayyorlanmoqda", "Texnik va narx taklifi, malaka hujjatlari"),
    Stage("deposit", "💳 Zakalat qo'yildi", "Kiritiladigan pul birja hisobida"),
    Stage("submitted", "📤 Ariza topshirildi", "Natijani kutyapman"),
    Stage("won", "🏆 Yutdik", "Shartnoma bosqichi", done=True),
    Stage("lost", "❌ Yutqazdik", "Boshqa ishtirokchi yutdi", done=True),
    Stage("dropped", "🚫 Qatnashmadim", "Fikrimdan qaytdim yoki ulgurmadim", done=True),
)
STAGE = {s.key: s for s in STAGES}
OPEN_STAGES = tuple(s.key for s in STAGES if not s.done)


class BoardError(ValueError):
    """A message for the person (bad link, lot not found …)."""


def stage_label(key: str) -> str:
    return STAGE[key].label if key in STAGE else key


class Board:
    def __init__(self, sessionmaker, tenders):
        self.sessionmaker = sessionmaker
        self.tenders = tenders  # TenderService: sources, catalog, price watch, lot statuses

    # ── reading ─────────────────────────────────────────────────────────────
    async def items(self) -> list[BoardItem]:
        """Every card, newest deadlines first inside a stage; deadlines/prices refreshed from the listings."""
        async with self.sessionmaker() as s:
            rows = list((await s.scalars(select(BoardItem))).all())
        live = await self._catalog_index()
        for it in rows:
            r = live.get((it.source, it.external_id))
            if r is not None:  # the site may move a deadline: show the current one
                it.deadline_at = r.deadline_at or it.deadline_at
                it.start_cost = r.start_cost or it.start_cost
        far = datetime.max.replace(tzinfo=now_utc().tzinfo)
        rows.sort(key=lambda it: (it.position, as_utc(it.deadline_at) or far, -it.id))
        return rows

    async def counts(self) -> dict[str, int]:
        async with self.sessionmaker() as s:
            got = (await s.execute(select(BoardItem.stage, func.count()).group_by(BoardItem.stage))).all()
        return {k: n for k, n in got}

    async def find(self, source: str, external_id: str) -> BoardItem | None:
        async with self.sessionmaker() as s:
            return await s.scalar(select(BoardItem).where(BoardItem.source == source,
                                                          BoardItem.external_id == external_id))

    async def get(self, item_id: int) -> BoardItem | None:
        async with self.sessionmaker() as s:
            return await s.get(BoardItem, item_id)

    # ── changing ────────────────────────────────────────────────────────────
    async def add(self, ref: str | int) -> tuple[BoardItem, bool]:
        """Put a lot on the board (stage «Qatnashaman»). `ref`: a lot link, «source-id», or an IT lot's db id.
        Returns (card, created); a lot already on the board is returned as it is."""
        source, external_id, lot = await self._resolve(ref)
        old = await self.find(source, external_id)
        if old is not None:
            if old.stage == "dropped":  # changed my mind again
                return await self.set_stage(old.id, "plan") or old, False
            return old, False
        item = BoardItem(source=source, external_id=external_id, stage="plan", note="")
        if lot is not None:
            self._fill_from_lot(item, lot)
        elif not await self._fill_from_catalog(item):
            await self._fill_from_site(item)
        async with self.sessionmaker() as s:
            s.add(item)
            await s.commit()
            await s.refresh(item)
        if lot is not None and lot.status != LotStatus.BIDDING:
            await self.tenders.set_status(lot.id, LotStatus.BIDDING)  # reminders on
        log.info("board.added", extra={"lot": f"{source}-{external_id}"})
        return item, True

    async def set_stage(self, item_id: int, stage: str) -> BoardItem | None:
        if stage not in STAGE:
            raise BoardError("Noma'lum bosqich")
        async with self.sessionmaker() as s:
            item = await s.get(BoardItem, item_id)
            if item is None:
                return None
            if item.stage != stage:
                item.stage, item.stage_at, item.position = stage, now_utc(), 0
                await s.commit()
        await self._sync_lot(item)
        log.info("board.stage", extra={"lot": f"{item.source}-{item.external_id}", "stage": stage})
        return item

    async def set_note(self, item_id: int, note: str) -> BoardItem | None:
        async with self.sessionmaker() as s:
            item = await s.get(BoardItem, item_id)
            if item is None:
                return None
            item.note = note.strip()[:2000]
            await s.commit()
            return item

    async def remove(self, item_id: int) -> BoardItem | None:
        async with self.sessionmaker() as s:
            item = await s.get(BoardItem, item_id)
            if item is None:
                return None
            await s.delete(item)
            await s.commit()
        item.stage = "dropped"
        await self._sync_lot(item)
        return item

    async def on_lot_status(self, lot: Lot, status: LotStatus) -> None:
        """«Qatnashamiz» / «Qatnashmaymiz» pressed in Telegram or on the IT lot page: keep the board in step."""
        item = await self.find(lot.source, lot.external_id)
        if status == LotStatus.BIDDING and (item is None or item.stage == "dropped"):
            await self.add(lot.id)
        elif status != LotStatus.BIDDING and item is not None and item.stage in OPEN_STAGES:
            await self.set_stage(item.id, "dropped")

    # ── helpers ─────────────────────────────────────────────────────────────
    async def _sync_lot(self, item: BoardItem) -> None:
        """An IT lot dropped from the board stops sending reminders; an open stage turns them on."""
        async with self.sessionmaker() as s:
            lot = await s.scalar(select(Lot).where(Lot.source == item.source, Lot.external_id == item.external_id))
        if lot is None:
            return
        if item.stage in OPEN_STAGES and lot.status != LotStatus.BIDDING:
            await self.tenders.set_status(lot.id, LotStatus.BIDDING)
        elif item.stage == "dropped" and lot.status == LotStatus.BIDDING:
            await self.tenders.set_status(lot.id, LotStatus.NOTIFIED)

    async def _resolve(self, ref: str | int) -> tuple[str, str, Lot | None]:
        from app.tenders.chat import ChatError, parse_ref

        async with self.sessionmaker() as s:
            if isinstance(ref, int) or str(ref).strip().isdigit():
                lot = await s.get(Lot, int(ref))
                if lot is None:
                    raise BoardError("Bunday lot bazada yo'q.")
                return lot.source, lot.external_id, lot
            try:
                source, external_id = parse_ref(str(ref).strip())
            except ChatError as e:
                raise BoardError(str(e)) from e
            lot = await s.scalar(select(Lot).where(Lot.source == source, Lot.external_id == external_id))
        return source, external_id, lot

    @staticmethod
    def _fill_from_lot(item: BoardItem, lot: Lot) -> None:
        item.title = lot.title or f"Lot {lot.external_id}"
        item.url, item.customer, item.region = lot.url or "", lot.customer_name, lot.customer_region
        item.start_cost, item.currency, item.deadline_at = lot.start_cost, lot.currency or "UZS", lot.deadline_at
        item.entry_money, item.advance = cards.lot_entry_money(lot), cards.lot_advance(lot)

    async def _catalog_index(self) -> dict:
        if self.tenders is None:
            return {}
        rows, _ = await self.tenders.catalog()
        return {(r.source, r.external_id): r for r in rows}

    async def _fill_from_catalog(self, item: BoardItem) -> bool:
        """A goods / service lot from the listings, with the card details the price watch already read."""
        r = (await self._catalog_index()).get((item.source, item.external_id))
        if r is None:
            return False
        pw = getattr(self.tenders, "prices", None)
        info = (await pw.lot_infos()).get(r.id, {}) if pw else {}
        detail = (await pw.cached_detail(r.id)) if pw else {}
        item.title = detail.get("title") or r.dish_title or r.title
        item.url, item.customer, item.region = r.url, detail.get("customer") or r.customer_name, r.customer_region
        item.start_cost, item.currency, item.deadline_at = r.start_cost, r.currency or "UZS", r.deadline_at
        if detail:
            item.entry_money = cards.entry_money(info.get("pledge_pct"), info.get("pledge_uzs"), info.get("fee"),
                                                 unknown=bool(info.get("pledge_unknown")))
            item.advance = cards.advance_text(info.get("advance_pct"), info.get("advance_uzs"), "UZS", item.source)
        return True

    async def _fill_from_site(self, item: BoardItem) -> None:
        """A lot in no listing (closed, or a page the bot never scanned): read its card from the site."""
        src = (self.tenders.sources if self.tenders else {}).get(item.source)
        if src is None:
            raise BoardError("Bu sayt hozir o'chirilgan.")
        try:
            rec = await asyncio.wait_for(src.get_lot(item.external_id), FETCH_TIMEOUT_S)
        except Exception as e:
            log.warning("board.fetch_failed", extra={"lot": f"{item.source}-{item.external_id}", "err": str(e)[:200]})
            raise BoardError("Lot saytdan o'qilmadi (telefon o'chiq yoki lot topilmadi). Keyinroq urinib ko'ring.") from e
        lot = Lot(source=item.source, external_id=item.external_id)
        from app.tenders.service import TenderService

        TenderService._apply(lot, rec, None)
        self._fill_from_lot(item, lot)
