"""xarid.uzex.uz — «Tanlov» (competition) via its public JSON API. Read-only.

Endpoints (seen in the site's own requests, checked 27.11.2026, no login, no token):
  POST https://xarid-api-purchase.uzex.uz/Common/GetCompetitions   {"region_ids": [], "from": 1, "to": 200}
  GET  https://xarid-api-purchase.uzex.uz/Common/GetCompetition/<id>
The list is newest first and has only the product category, so — like «taklif so'rovi» — the keyword
filter runs on the category and cards are opened only for IT-looking categories.
Attachments are served by xarid-api-trade, which answers only the site's own page (every request carries a
token its JavaScript makes). The bot does not imitate that over HTTP: for IT lots it opens the lot page in
the phone's Chrome and presses the page's own «Faylni yuklab olish» button (DOWNLOAD_JS below); without
the phone the file names stay in the description and the lot page link is the way in.
The bot introduces itself by its own name (USER_AGENT below).
"""

from __future__ import annotations

import base64
import json
import logging
import re
from pathlib import Path
from typing import Any

from app.tenders.http import FileTooLarge, PoliteClient
from app.tenders.schemas import LotFile, LotRecord, LotSummary
from app.tenders.timeutil import now_utc, parse_local

log = logging.getLogger(__name__)

API = "https://xarid-api-purchase.uzex.uz"
SITE = "https://xarid.uzex.uz"
USER_AGENT = "ai-agent-tender/1.0 (tender monitoring bot)"
LOT_TYPE = "Tanlov"
OPEN_STATUS = "Опубликован"
PAGE = 200
MAX_PAGES = 15
TZ_HINT = re.compile(r"техн|texnik|тз|\btz\b|задани|topshiriq|топшириқ", re.I)
CHUNK = 500_000  # base64 characters per DevTools call

FILES_READY_JS = "document.querySelectorAll('.download-file button').length > 0"
# Press the page's own download button for one file and keep the Blob it builds, instead of letting
# Chrome save it to the phone's Downloads folder. Returns {size, type} or {err}; the bytes stay in
# window.__xf_b64 for the reader to fetch in chunks.
DOWNLOAD_JS = r"""(async () => {
  if (!window.__xf_cap) {
    window.__xf_cap = [];
    const orig = URL.createObjectURL;
    URL.createObjectURL = function (b) {
      if (b instanceof Blob) window.__xf_cap.push(b);
      return orig.call(URL, b);
    };
    const click = HTMLAnchorElement.prototype.click;
    HTMLAnchorElement.prototype.click = function () {
      if ((this.href || '').startsWith('blob:')) return;  // keep it off the phone's Downloads
      return click.call(this);
    };
  }
  const name = %(name)s, index = %(index)d, max = %(max)d;
  const boxes = [...document.querySelectorAll('.download-file')];
  const box = boxes.find(b => ((b.querySelector('.download-file__info') || {}).textContent || '').includes(name))
    || boxes[index];
  const btn = box && box.querySelector('button');
  if (!btn) return {err: 'fayl tugmasi topilmadi'};
  const before = window.__xf_cap.length;
  btn.click();
  for (let i = 0; i < 90 && window.__xf_cap.length === before; i++) await new Promise(r => setTimeout(r, 500));
  if (window.__xf_cap.length === before) return {err: 'fayl kelmadi (45 s)'};
  const blob = window.__xf_cap[window.__xf_cap.length - 1];
  window.__xf_cap.length = 0;
  if (blob.size > max) return {err: 'too_big', size: blob.size};
  window.__xf_b64 = await new Promise(r => {
    const fr = new FileReader();
    fr.onload = () => r(String(fr.result).split(',')[1] || '');
    fr.readAsDataURL(blob);
  });
  return {size: blob.size, type: blob.type, len: window.__xf_b64.length};
})()"""


def lot_url(lot_id: int | str) -> str:
    return f"{SITE}/purchase/competition/detail/{lot_id}"


def _clean(v: Any) -> str:
    return " ".join(str(v).replace("\xa0", " ").split()) if v else ""


def _region(row: dict) -> str | None:
    parts = [_clean(row.get("customer_region_name")), _clean(row.get("customer_district_name"))]
    return ", ".join(p for p in parts if p) or None


def parse_list_row(row: dict) -> LotSummary:
    return LotSummary(
        source="xarid_tanlov",
        external_id=str(row["id"]),
        url=lot_url(row["id"]),
        title=_clean(row.get("category_name")) or f"Lot {row['id']}",
        deadline_at=parse_local(row.get("end_date_submitting_offers")),
        start_cost=row.get("cost"),
        currency=_clean(row.get("currency_name")) or "UZS",
        customer_region=_region(row),
        lot_type=LOT_TYPE,
        title_is_category=True,
    )


def items(d: dict) -> list[dict]:
    """Item lines in the shape app/tenders/prices.py reads from raw["items"]."""
    out = []
    for x in d.get("js_details") or []:
        unit = next((_clean(p.get("user_value")) for p in x.get("js_properties") or []
                     if isinstance(p, dict) and "измерения" in (p.get("property_name") or "")), "")
        out.append({"n": _clean(x.get("product_name")), "q": x.get("quantity"), "u": unit or _clean(x.get("unit_name")),
                    "p": x.get("price") or 0})
    return [i for i in out if i["n"]]


def lot_files(d: dict) -> list[LotFile]:
    """The lot's attachments; `path` starts with the lot id, because the download needs its page."""
    out = []
    for i, f in enumerate(d.get("js_files") or []):
        name = _clean(f.get("custom_name") or f.get("file_name"))
        if not name or not f.get("file_name"):
            continue
        ext = (_clean(f.get("file_ext")) or Path(name).suffix.lstrip(".")).lower() or None
        out.append(LotFile(
            kind="tz" if TZ_HINT.search(name) else "additional",
            label=name, name=name, ext=ext,
            path=f"{d['id']}/{i}/{_clean(f.get('file_path')).strip('/')}/{_clean(f.get('file_name'))}",
        ))
    return out


def parse_lot(d: dict) -> LotRecord:
    lines = []
    for x in d.get("js_details") or []:
        desc = _clean(x.get("description"))
        lines.append(f"- {_clean(x.get('product_name'))}, {x.get('quantity') or '?'} × {x.get('price') or '?'} = "
                     f"{x.get('cost') or '?'} so'm" + (f". {desc}" if desc else ""))
    names = list(dict.fromkeys(_clean(x.get("product_name")) for x in d.get("js_details") or []))
    names = [n for n in names if n]
    files = [_clean(f.get("custom_name") or f.get("file_name")) for f in d.get("js_files") or []]
    description = "\n".join(p for p in [
        _clean(d.get("competition_description")),
        f"To'lov sharti: {_clean(d.get('competition_bid_reg_form'))}" if d.get("competition_bid_reg_form") else "",
        f"Yetkazish manzili: {_clean(d.get('delivery_address'))}" if d.get("delivery_address") else "",
        f"Yetkazish muddati: {d.get('delivery_days')} kun" if d.get("delivery_days") else "",
        "Pozitsiyalar:", *lines,
        ("Fayllar (lot sahifasida): " + ", ".join(f for f in files if f)) if files else "",
    ] if p).strip()
    end = parse_local(d.get("end_date_submitting_offers"))
    return LotRecord(
        source="xarid_tanlov",
        external_id=str(d["id"]),
        url=lot_url(d["id"]),
        title="; ".join(names)[:300] or _clean(d.get("category_name")) or f"Lot {d['id']}",
        description=description,
        deadline_at=end,
        published_at=parse_local(d.get("published_date") or d.get("start_date_submitting_offers")),
        start_cost=d.get("cost"),
        currency=_clean(d.get("currency_name")) or "UZS",
        customer_name=_clean(d.get("customer_name")) or None,
        customer_tin=_clean(d.get("customer_inn")) or None,
        customer_region=_clean(d.get("customer_address")) or None,
        lot_type=LOT_TYPE,
        execution_days=d.get("delivery_days") or None,
        valuation_method="Tanlov (eng yaxshi taklif)",
        platform_status=_clean(d.get("status_name")) or None,
        is_open=_clean(d.get("status_name")) == OPEN_STATUS and (end is None or end > now_utc()),
        files=lot_files(d),
        raw={"items": items(d), "id": d.get("id")},
    )


class XaridTanlovSource:
    name = "xarid_tanlov"
    title = "xarid.uzex.uz (tanlov)"
    scan_descriptions = False  # open cards only for IT categories
    phone_files = True  # attachments come through the phone, so only IT lots get them

    def __init__(self, *, delay_s: float = 2.5, client: PoliteClient | None = None, browser=None):
        self.browser = browser  # PhoneBrowser, or None: then files cannot be downloaded
        self.http = client or PoliteClient(
            delay_s=delay_s, headers={"User-Agent": USER_AGENT, "Origin": SITE, "Referer": f"{SITE}/"})

    async def list_open(self) -> list[LotSummary]:
        out: dict[str, LotSummary] = {}
        now = now_utc()
        closed_pages = 0
        for page in range(MAX_PAGES):
            start = page * PAGE + 1
            rows = await self.http.post_json(f"{API}/Common/GetCompetitions",
                                             {"region_ids": [], "from": start, "to": start + PAGE - 1})
            if not isinstance(rows, list):
                raise ValueError("xarid GetCompetitions: expected a list")
            opened = 0
            for row in rows:
                lot = parse_list_row(row)
                if lot.deadline_at and lot.deadline_at <= now:
                    continue
                opened += 1
                out.setdefault(lot.external_id, lot)
            closed_pages = 0 if opened else closed_pages + 1
            total = rows[0].get("total_count", 0) if rows else 0
            # newest first: two pages in a row with nothing open → the rest is history
            if len(rows) < PAGE or start + PAGE > total or closed_pages >= 2:
                break
        log.info("xarid_tanlov.list_open", extra={"count": len(out)})
        return list(out.values())

    async def get_lot(self, external_id: str) -> LotRecord:
        data = await self.http.get_json(f"{API}/Common/GetCompetition/{external_id}")
        if not isinstance(data, dict) or "id" not in data:
            raise ValueError(f"xarid GetCompetition {external_id}: unexpected response")
        return parse_lot(data)

    async def download(self, file: LotFile, dest: Path, *, max_bytes: int) -> int:
        """Open the lot page in the phone's Chrome and take the file its own button gives."""
        if self.browser is None:
            raise RuntimeError("xarid tanlov fayllari faqat telefon orqali olinadi (telefon sozlanmagan)")
        lot_id, index, *_ = file.path.split("/")
        js = DOWNLOAD_JS % {"name": json.dumps(file.name or ""), "index": int(index), "max": int(max_bytes)}
        async with self.browser.page(lot_url(lot_id)) as tab:
            if not await self.browser.wait_for(tab, FILES_READY_JS, limit_s=40):
                raise RuntimeError("lot sahifasida fayllar ko'rinmadi")
            res = await tab.eval(js) or {}
            if res.get("err") == "too_big":
                raise FileTooLarge(f"{file.name}: {res.get('size')} bayt")
            if res.get("err"):
                raise RuntimeError(res["err"])
            parts = [await tab.eval(f"window.__xf_b64.slice({i}, {i + CHUNK})") for i in range(0, res["len"], CHUNK)]
            await tab.eval("window.__xf_b64 = null")
        data = base64.b64decode("".join(parts))
        if len(data) != res.get("size"):
            raise RuntimeError(f"fayl to'liq kelmadi: {len(data)} / {res.get('size')} bayt")
        dest.parent.mkdir(parents=True, exist_ok=True)
        tmp = dest.with_name(dest.name + ".part")
        tmp.write_bytes(data)
        tmp.replace(dest)
        log.info("xarid_tanlov.file_saved", extra={"lot": lot_id, "file": file.name, "bytes": len(data)})
        return len(data)

    async def aclose(self) -> None:
        await self.http.aclose()
