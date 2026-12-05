"""Telegram texts for tenders (Uzbek, HTML). All source text is escaped — it is untrusted."""

from __future__ import annotations

from datetime import datetime
from html import escape as _escape

from aiogram.filters.callback_data import CallbackData
from aiogram.types import InlineKeyboardMarkup
from aiogram.utils.keyboard import InlineKeyboardBuilder

from app.db.models import Lot, LotStatus
from app.tenders.catalog import CatalogRow
from app.tenders.timeutil import fmt_local, remaining_uz

UNKNOWN_CUSTOMER = "buyurtmachi noma'lum"
SOURCE_NAME = {"etender": "etender", "xarid": "xarid", "xarid_tanlov": "xarid tanlov",
               "xarid_auction": "xarid auksion", "hayotbirja": "Hayot birja"}
# Full site names for the site's source filter and notes (order = order in the filter).
SOURCE_SITE = {"etender": "etender.uzex.uz", "xarid": "xarid.uzex.uz (taklif so'rovi)",
               "xarid_tanlov": "xarid.uzex.uz (tanlov)", "xarid_auction": "xarid.uzex.uz (auksion)",
               "hayotbirja": "xt-xarid.uz (Hayot birja)"}
ALL_SITES = "etender.uzex.uz, xarid.uzex.uz va xt-xarid.uz (Hayot birja)"
VERDICT_BADGE = {"QATNASHAMIZ": "✅ QATNASHAMIZ", "SHARTLI": "🟡 SHARTLI", "YO'Q": "❌ YO'Q"}
STATUS_UZ = {
    LotStatus.NEW: "🆕 yangi",
    LotStatus.NOTIFIED: "📬 xabar qilingan",
    LotStatus.IGNORED: "🚫 kerak emas",
    LotStatus.BIDDING: "📌 qatnashyapmiz",
    LotStatus.CLOSED: "🔒 yopilgan",
}


def esc(value) -> str:
    return _escape(str(value), quote=False) if value is not None else ""


def lot_link(lot: Lot | CatalogRow, text: str | None = None) -> str:
    """Clickable lot number (HTML). Falls back to plain text when the lot has no http(s) URL."""
    label = esc(text if text is not None else lot.external_id)
    url = lot.url or ""
    if not url.startswith(("http://", "https://")):
        return label
    return f'<a href="{_escape(url, quote=True)}">{label}</a>'


def short(text: str | None, limit: int) -> str:
    text = " ".join((text or "").split())
    return text if len(text) <= limit else text[: limit - 1].rstrip() + "…"


def money_uzs(amount: float | None, currency: str = "UZS") -> str:
    if amount is None:
        return "noma'lum"
    if currency != "UZS":
        return f"{amount:,.0f} {currency}".replace(",", " ")
    if amount >= 1e9:
        return f"{amount / 1e9:.2f}".rstrip("0").rstrip(".") + " mlrd so'm"
    if amount >= 1e6:
        return f"{amount / 1e6:.1f}".rstrip("0").rstrip(".") + " mln so'm"
    return f"{amount:,.0f}".replace(",", " ") + " so'm"


def money_exact(amount: float, currency: str = "UZS") -> str:
    """To the so'm (tiyin only when there are any): «150 001 200 so'm», «41 620 870,20 so'm»."""
    unit = "so'm" if currency == "UZS" else currency
    text = f"{amount:,.2f}" if abs(amount - round(amount)) >= 0.005 else f"{round(amount):,}"
    return text.replace(",", " ").replace(".", ",") + f" {unit}"


def pct_text(pct: float) -> str:
    """The share as the site gives it, to 2 decimals: 15 → «15%», 98.2903 → «98,29%»."""
    return f"{round(pct, 2):g}".replace(".", ",") + "%"


# Where the advance is when a lot card does not state it
ADVANCE_ELSEWHERE = {"xarid_tanlov": "lot hujjatlarida yozilgan (AI chatdan so'rang)",
                     "xarid_auction": "auksion sahifasida ko'rsatilmaydi"}


def advance_amount(lot: Lot) -> float | None:
    """The advance sum: the stored share is exact (not rounded), so share × start price gives the site's sum."""
    if lot.advance_percent is None or lot.start_cost is None:
        return None
    return lot.advance_percent * lot.start_cost / 100


def advance_text(pct: float | None, amount: float | None, currency: str = "UZS", source: str | None = None) -> str:
    """«30% = 134 392 500 so'm», «yo'q», or where to find it — never a guess."""
    if pct is None:
        return ADVANCE_ELSEWHERE.get(source or "", "noma'lum")
    if pct == 0 or amount == 0:
        return "yo'q"
    return pct_text(pct) + (f" = {money_exact(amount, currency)}" if amount is not None else "")


def lot_advance(lot: Lot) -> str:
    return advance_text(lot.advance_percent, advance_amount(lot), lot.currency or "UZS", lot.source)


def entry_money(pct: float | None, pledge: float | None, fee: float | None = None, currency: str = "UZS",
                unknown: bool = False) -> str:
    """«Kiritiladigan pul» — what has to be on the exchange account to bid, to the so'm:
    zakalat (blocked while bidding) + the operator's fee where it is known (Hayot birja: 0,15%, at most)."""
    parts = []
    if unknown:
        parts.append("zakalat noma'lum (saytda tekshiring)")
    elif pct:
        parts.append(f"zakalat {pct_text(pct)}" + (f" = {money_exact(pledge, currency)}" if pledge is not None else ""))
    if fee:
        parts.append(f"birja komissiyasi {money_exact(fee)} gacha")
    if not parts:
        return "kerak emas (zakalat yo'q)"
    text = " + ".join(parts)
    if fee and pct and pledge is not None and not unknown and currency == "UZS":
        text += f" → jami {money_exact(pledge + fee)} gacha"
    return text


def lot_fee(lot: Lot) -> float | None:
    """The operator's fee the bot knows for certain: Hayot birja only."""
    if lot.source != "hayotbirja" or lot.currency != "UZS":
        return None
    from app.tenders.sources.hayotbirja import fee_uzs

    return fee_uzs(lot.start_cost)


def lot_entry_money(lot: Lot) -> str:
    unknown = lot.pledge_percent is None and lot.source == "hayotbirja"
    return entry_money(lot.pledge_percent, lot.pledge_amount, lot_fee(lot), lot.currency or "UZS", unknown)


def usd(amount: float | None, currency: str, rate: float | None) -> float | None:
    if amount is None:
        return None
    if currency == "USD":
        return amount
    if currency == "UZS" and rate:
        return amount / rate
    return None


def fmt_usd(value: float | None) -> str:
    return f"≈ ${value:,.0f}" if value is not None else ""


def pledge_usd(lot: Lot) -> float | None:
    return usd(lot.pledge_amount, lot.currency, lot.usd_rate)


def pledge_line(lot: Lot, used_usd: float, limit_usd: float) -> str:
    line = "Kiritiladigan pul: " + lot_entry_money(lot)
    if not lot.pledge_percent:
        return line
    value = pledge_usd(lot)
    if value is not None:
        line += f" ({fmt_usd(value)})"
        if limit_usd:
            if used_usd + value <= limit_usd:
                line += " ✅ limit ichida"
            elif used_usd:
                line += f" ❌ limitdan oshadi (band: ${used_usd:,.0f} / ${limit_usd:,.0f})"
            else:
                line += f" ❌ limitdan oshadi (limit ${limit_usd:,.0f})"
    return line


def header(lot: Lot, prefix: str = "🆕 Yangi IT lot") -> str:
    a = lot.analysis or {}
    if not a:
        return f"{prefix} — ⏳ AI tahlili kutilmoqda"
    if a.get("error"):
        return f"{prefix} — ⚠️ baholanmagan"
    badge = VERDICT_BADGE.get(lot.verdict or "", lot.verdict or "?")
    win = a.get("win_chance_percent") or []
    win_txt = f", yutish ≈ {win[0]}–{win[1]}%" if len(win) == 2 else ""
    return f"{prefix} — {badge} (fit {a.get('fit_score', '?')}/100{win_txt})"


def lot_card(lot: Lot, *, used_usd: float = 0.0, limit_usd: float = 0.0, now: datetime | None = None) -> str:
    cost_usd = usd(lot.start_cost, lot.currency, lot.usd_rate)
    lines = [
        f"<b>{esc(header(lot))}</b>",
        f"📌 <b>{esc(lot.external_id)}</b> — {esc(short(lot.customer_name, 90) or UNKNOWN_CUSTOMER)}",
        f"🏛 {esc(SOURCE_NAME.get(lot.source, lot.source))} · {esc(lot.lot_type or '?')}",
        f"🛠 {esc(short((lot.analysis or {}).get('summary_uz') or lot.title, 220))}",
        f"💰 {esc(money_uzs(lot.start_cost, lot.currency))}"
        + (f" ({fmt_usd(cost_usd)})" if cost_usd is not None else "")
        + f" | {esc(pledge_line(lot, used_usd, limit_usd))}",
    ]
    weights = []
    if lot.price_weight is not None and lot.tech_weight is not None:
        weights.append(f"Narx {lot.price_weight:g}% / texnik {lot.tech_weight:g}%")
    elif lot.valuation_method:
        weights.append(lot.valuation_method)
    if lot.pass_mark is not None:
        weights.append(f"O'tish bali {lot.pass_mark:g}")
    if weights:
        lines.append("⚖️ " + esc(" | ".join(weights)))
    lines.append(f"⏰ Topshirish: {fmt_local(lot.deadline_at)} ({remaining_uz(lot.deadline_at, now)})")
    a = lot.analysis or {}
    blockers = [b.rstrip(" .") for b in a.get("blockers") or []]
    risks = [r.rstrip(" .") for r in a.get("risks") or []]
    if blockers:
        lines.append("⛔ To'siqlar: " + esc(short("; ".join(blockers[:2]), 300)))
    if risks:
        lines.append("⚠️ Risklar: " + esc(short("; ".join(risks[:2]), 300)))
    elif lot.matched_keywords:
        lines.append("🏷 " + esc(", ".join(lot.matched_keywords[:6])))
    lines.append(f"🔗 {lot_link(lot, 'Saytda ochish')}: {esc(lot.url)}")
    return "\n".join(lines)


def lot_full(lot: Lot, *, used_usd: float = 0.0, limit_usd: float = 0.0, now: datetime | None = None) -> str:
    out = [lot_card(lot, used_usd=used_usd, limit_usd=limit_usd, now=now), ""]
    out.append(f"<b>Holat:</b> {STATUS_UZ.get(lot.status, lot.status)} · sayt: {esc(lot.platform_status or '?')}")
    out.append(f"<b>Turi:</b> {esc(lot.lot_type or '?')} · <b>Viloyat:</b> {esc(lot.customer_region or '?')}"
               f" · <b>INN:</b> {esc(lot.customer_tin or '?')}")
    terms = [
        f"avans {lot_advance(lot)}",
        f"to'lov {lot.payment_days} kun" if lot.payment_days else None,
        f"ish muddati {lot.execution_days} kun" if lot.execution_days else None,
        f"kafolat {lot.warranty}" if lot.warranty else None,
    ]
    out.append("<b>Shartlar:</b> " + esc(", ".join(t for t in terms if t) or "noma'lum"))
    out.append(f"<b>E'lon:</b> {fmt_local(lot.published_at)} · <b>Til:</b> {esc(', '.join(lot.languages) or '?')}"
               f" · <b>Moliya:</b> {esc(lot.financing_source or '?')}")
    if lot.criteria:
        out.append("\n<b>Texnik mezonlar:</b>")
        for c in lot.criteria[:12]:
            score = f" — {c.get('max_score'):g} ball" if c.get("max_score") is not None else ""
            out.append(f"• {esc(short(c.get('label'), 160))}{score}")
    if lot.qualification:
        out.append("\n<b>Malaka talablari:</b>")
        out.extend(f"• {esc(short(q, 200))}" for q in lot.qualification[:10])
    if lot.files:
        out.append("\n<b>Fayllar:</b> " + esc(", ".join(
            f"{f.get('label')}{' ✓' if f.get('local') else ''}" for f in lot.files)))
    a = lot.analysis or {}
    for key, title in [("blockers", "⛔ To'siqlar"), ("contradictions", "↔️ Qarama-qarshiliklar"),
                       ("questions_for_customer_uz", "❓ Buyurtmachiga savollar")]:
        if a.get(key):
            out.append(f"\n<b>{title}:</b>")
            out.extend(f"• {esc(short(x, 250))}" for x in a[key][:8])
    if a.get("verdict_reason_uz"):
        out.append(f"\n<b>Xulosa:</b> {esc(a['verdict_reason_uz'])}")
    if a and not a.get("error"):
        tech = a.get("estimated_tech_score") or []
        extra = []
        if len(tech) == 2:
            extra.append(f"taxminiy texnik ball {tech[0]:g}–{tech[1]:g}"
                         + (f" (o'tish {a['pass_mark']:g})" if a.get("pass_mark") is not None else ""))
        if a.get("hardware_or_server_required"):
            extra.append(f"server/uskuna: {short(a['hardware_or_server_required'], 160)}")
        q_deadline = (a.get("key_dates") or {}).get("questions_deadline_estimate")
        if q_deadline:
            extra.append(f"savol muddati (taxmin): {q_deadline}")
        if extra:
            out.append("<b>AI:</b> " + esc("; ".join(extra)))
        docs = a.get("_docs") or []
        if docs:
            read = [d["label"] for d in docs if d.get("mode") != "skipped"]
            missed = [f"{d['label']} ({d.get('note')})" for d in docs if d.get("mode") == "skipped"]
            out.append("📄 <i>O'qildi: " + esc(", ".join(read) or "—")
                       + ("; o'qilmadi: " + esc(short(", ".join(missed), 250)) if missed else "") + "</i>")
    elif a.get("error"):
        out.append(f"\n⚠️ <b>AI baholamadi:</b> {esc(short(a.get('detail') or a['error'], 250))}. "
                   "Qayta urinish: /analyze " + esc(lot.external_id))
    return "\n".join(out)


def change_message(lot: Lot, changes: list[str]) -> str:
    return "\n".join(
        [
            "<b>🔄 O'zgarish</b>",
            f"📌 <b>{esc(lot.external_id)}</b> — {esc(short(lot.customer_name, 90))}",
            f"🛠 {esc(short(lot.title, 160))}",
            *[f"• {esc(c)}" for c in changes],
            f"🔗 {esc(lot.url)}",
        ]
    )


VERDICT_DOT = {"QATNASHAMIZ": "✅", "SHARTLI": "🟡", "YO'Q": "❌"}


def one_line(lot: Lot, now: datetime | None = None) -> str:
    a = lot.analysis or {}
    dot = VERDICT_DOT.get(lot.verdict or "", "⚠️" if a.get("error") else "•")
    fit = f" ({a['fit_score']})" if a.get("fit_score") is not None else ""
    return (
        f"{dot}{fit} <b>{lot_link(lot)}</b> {esc(short(lot.title, 70))} — "
        f"{esc(money_uzs(lot.start_cost, lot.currency))}, {remaining_uz(lot.deadline_at, now)}"
    )


# ── Disposable tableware ──
def dish_card(r: CatalogRow, now: datetime) -> str:
    lines = ["🥤 <b>BIR MARTALIK IDISH — yangi lot</b>", "",
             f"📌 <b>{lot_link(r)}</b> · {esc(SOURCE_NAME.get(r.source, r.source))}"
             + (f" · {esc(r.lot_type)}" if r.lot_type else ""),
             f"<b>{esc(short(r.dish_title, 300))}</b>"]
    if r.dish_names and r.dish_names != r.dish_title:
        lines.append(f"📦 {esc(short(r.dish_names, 400))}")
    lines.append(f"💰 {esc(money_uzs(r.start_cost, r.currency))}")
    if r.pledge_uzs is not None or r.pledge_unknown or r.fee:
        lines.append("💳 Kiritiladigan pul: " + esc(entry_money(r.pledge_pct, r.pledge_uzs, r.fee,
                                                                 unknown=r.pledge_unknown)))
    if r.advance_pct is not None or r.source in ADVANCE_ELSEWHERE:
        lines.append(f"💵 Avans: {esc(advance_text(r.advance_pct, r.advance_uzs, 'UZS', r.source))}")
    if r.deadline_at:
        lines.append(f"⏰ {fmt_local(r.deadline_at)} ({remaining_uz(r.deadline_at, now)})")
    lines.append(f"🏢 {esc(r.customer_name or UNKNOWN_CUSTOMER)}"
                 + (f" · {esc(r.customer_region)}" if r.customer_region else ""))
    return "\n".join(lines)


def link_keyboard(url: str) -> InlineKeyboardMarkup:
    kb = InlineKeyboardBuilder()
    kb.button(text="🔗 Saytda ochish", url=url)
    return kb.as_markup()


# ── Keyboards ───────────────────────────────────────────────────────────────
class TenderAction(CallbackData, prefix="tnd"):
    action: str  # bid | ignore | full | unbid
    lot_id: int


class TenderMenu(CallbackData, prefix="tmenu"):
    action: str  # open | dishes | bidding | scan | status | report


def lot_keyboard(lot: Lot) -> InlineKeyboardMarkup:
    kb = InlineKeyboardBuilder()
    if lot.status == LotStatus.BIDDING:
        kb.button(text="↩️ Qatnashmaymiz", callback_data=TenderAction(action="unbid", lot_id=lot.id))
    else:
        kb.button(text="📌 Qatnashamiz", callback_data=TenderAction(action="bid", lot_id=lot.id))
    if lot.status != LotStatus.IGNORED:
        kb.button(text="🚫 Kerak emas", callback_data=TenderAction(action="ignore", lot_id=lot.id))
    kb.button(text="📄 To'liq", callback_data=TenderAction(action="full", lot_id=lot.id))
    kb.button(text="🔗 Saytda ochish", url=lot.url)
    kb.adjust(2, 2)
    return kb.as_markup()


def tender_menu_keyboard() -> InlineKeyboardMarkup:
    kb = InlineKeyboardBuilder()
    kb.button(text="📋 Ochiq lotlar", callback_data=TenderMenu(action="open"))
    kb.button(text="🥤 Bir martalik idishlar", callback_data=TenderMenu(action="dishes"))
    kb.button(text="📋 Qatnashaman", callback_data=TenderMenu(action="bidding"))
    kb.button(text="🔄 Hozir tekshirish", callback_data=TenderMenu(action="scan"))
    kb.button(text="📊 Hisobot", callback_data=TenderMenu(action="report"))
    kb.button(text="🩺 Holat", callback_data=TenderMenu(action="status"))
    kb.adjust(2, 2, 2)
    return kb.as_markup()
