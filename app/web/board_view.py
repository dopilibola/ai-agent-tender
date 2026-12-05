"""📋 «Qatnashaman» page: a kanban board of the lots I take part in (columns = stages, like a CRM pipeline).

Cards move between columns by dragging (app.js posts the new stage) or with the stage menu on the card, which
works without JavaScript too.
"""

from __future__ import annotations

from datetime import timedelta

from app.db.models import BoardItem
from app.tenders import cards as tc
from app.tenders.board import OPEN_STAGES, STAGES, stage_label
from app.tenders.timeutil import as_utc, fmt_local, now_utc, remaining_uz
from app.web import views
from app.web.views import Ctx, chat_button, h, icon, layout, stat

views.CSS += """
.kanban{display:grid;grid-auto-flow:column;grid-auto-columns:minmax(272px,1fr);gap:12px;overflow-x:auto;
padding:2px 2px 12px;align-items:start}
.kcol{background:var(--soft);border-radius:16px;padding:10px;min-height:160px;display:flex;flex-direction:column;gap:8px;
border:2px dashed transparent;transition:border-color .12s,background .12s}
.kcol.over{border-color:var(--brand);background:var(--brand-bg)}
.kcol>header{display:flex;align-items:baseline;gap:8px;padding:2px 6px 4px}.kcol>header b{font-weight:500;font-size:14px}
.kcol>header .n{margin-left:auto;color:var(--muted);font-size:13px}
.kcol>header small{display:block;color:var(--muted);font-size:12px}
.kcol.done{opacity:.92}.kcol .empty{color:var(--faint);font-size:13px;text-align:center;padding:18px 6px}
.kcard{background:var(--card);border:1px solid var(--line);border-radius:12px;padding:10px 12px;box-shadow:var(--e0);
cursor:grab;display:flex;flex-direction:column;gap:6px;font-size:13px}
.kcard.dragging{opacity:.45}.kcard:active{cursor:grabbing}
.kcard .t{font-size:14px;font-weight:500;line-height:1.35;color:var(--ink);overflow:hidden;display:-webkit-box;
-webkit-line-clamp:3;-webkit-box-orient:vertical}
.kcard .m{color:var(--muted);display:flex;flex-wrap:wrap;gap:2px 8px}
.kcard .money{display:grid;grid-template-columns:auto 1fr;gap:2px 8px}.kcard .money span{color:var(--muted)}
.kcard .dl.soon{color:var(--bad);font-weight:500}.kcard .dl.past{color:var(--faint);text-decoration:line-through}
.kcard .res{background:var(--brand-bg);border-radius:8px;padding:6px 8px;color:var(--ink)}
.kcard .note{background:var(--soft);border-radius:8px;padding:6px 8px;white-space:pre-wrap;color:var(--ink)}
.kcard .acts{display:flex;gap:6px;align-items:center;flex-wrap:wrap;margin-top:2px}
.kcard select{height:32px;font-size:13px;padding:0 8px;max-width:100%}
.kcard details summary{cursor:pointer;color:var(--brand);font-size:13px;list-style:none}
.kcard details textarea{width:100%;min-height:70px;margin:6px 0}
.kcard button.x{background:none;color:var(--faint);height:32px;padding:0 8px;border:0}.kcard button.x:hover{color:var(--bad)}
form.addlot{display:flex;gap:8px;flex-wrap:wrap;margin:0 0 14px}form.addlot input{flex:1 1 420px;min-width:260px}
"""


def _deadline(it: BoardItem, now) -> str:
    if not it.deadline_at:
        return '<span class="dl">muddat noma\'lum</span>'
    dl = as_utc(it.deadline_at)
    if dl <= now:
        return f'<span class="dl past">{h(fmt_local(dl))}</span>'
    cls = " soon" if it.stage in OPEN_STAGES and dl - now < timedelta(days=2) else ""
    return f'<span class="dl{cls}">{h(fmt_local(dl))} · {h(remaining_uz(dl, now))}</span>'


def _card(ctx: Ctx, it: BoardItem, now) -> str:
    key = f"{it.source}-{it.external_id}"
    options = "".join(f'<option value="{s.key}"{" selected" if s.key == it.stage else ""}>{h(s.label)}</option>'
                      for s in STAGES)
    csrf = f'<input type="hidden" name="csrf" value="{h(ctx.csrf)}"><input type="hidden" name="back" value="{h(ctx.here)}">'
    money = [("Narx", tc.money_uzs(it.start_cost, it.currency) if it.start_cost else "noma'lum")]
    if it.entry_money:
        money.append(("Kiritiladigan pul", it.entry_money))
    if it.advance:
        money.append(("Avans", it.advance))
    note = f'<div class="note">{h(it.note)}</div>' if it.note else ""
    if it.result:
        checked = f" · {fmt_local(it.checked_at)}" if it.checked_at else ""
        note = f'<div class="res" title="Saytdan o\'qilgan natija{h(checked)}">{h(it.result)}</div>' + note
    summary = "Izohni o'zgartirish" if it.note else "+ Izoh qo'shish"
    return f"""<article class="kcard" draggable="true" data-id="{it.id}" id="b{it.id}">
<a class="t" href="{h(it.url or '#')}" target="_blank" rel="noopener noreferrer nofollow">{h(it.title or key)}</a>
<div class="m"><span>{h(tc.SOURCE_NAME.get(it.source, it.source))} · №{h(it.external_id)}</span>{_deadline(it, now)}</div>
<div class="m">{h(it.customer or '')}{(' · ' + h(it.region)) if it.region else ''}</div>
<div class="money">{''.join(f'<span>{h(k)}</span><b>{h(v)}</b>' for k, v in money)}</div>{note}
<div class="acts"><form method="post" action="{h(ctx.url(f'/board/{it.id}/stage'))}" class="stagef">{csrf}
<select name="stage" aria-label="Bosqich">{options}</select>
<noscript><button class="xs" type="submit">OK</button></noscript></form>
{chat_button(ctx, key)}
<form method="post" action="{h(ctx.url(f'/board/{it.id}/check'))}">{csrf}
<button class="btn ghost xs" type="submit"
title="Lotning saytdagi holati va g'olibini hozir tekshirish">Natijani tekshirish</button>
</form></div>
<details><summary>{h(summary)}</summary>
<form method="post" action="{h(ctx.url(f'/board/{it.id}/note'))}">{csrf}
<textarea name="note" maxlength="2000"
placeholder="Masalan: bank kafolati olish kerak, hujjatlarni kim tayyorlaydi">{h(it.note)}</textarea>
<button class="btn xs" type="submit">Saqlash</button></form>
<form method="post" action="{h(ctx.url(f'/board/{it.id}/remove'))}">{csrf}
<button class="x" type="submit" title="Ro'yxatdan olib tashlash">Ro'yxatdan olib tashlash</button></form></details>
</article>"""


def board_page(ctx: Ctx, items: list[BoardItem]) -> str:
    now = now_utc()
    by_stage: dict[str, list[BoardItem]] = {s.key: [] for s in STAGES}
    for it in items:
        by_stage.setdefault(it.stage, []).append(it)
    open_items = [it for it in items if it.stage in OPEN_STAGES]
    soon = sum(1 for it in open_items if it.deadline_at and timedelta(0) < as_utc(it.deadline_at) - now < timedelta(days=2))
    stats = (stat("Jarayonda", len(open_items), "ochiq bosqichlardagi lotlar", blue=True)
             + stat("Muddati yaqin", soon, "2 kundan kam qolgan")
             + stat("Yutdik", len(by_stage["won"]), f"yutqazdik: {len(by_stage['lost'])}", blue=True)
             + stat("Topshirildi", len(by_stage["submitted"]), "natija kutilmoqda"))
    add = (f'<form class="addlot" method="post" action="{h(ctx.url("/board/add"))}">'
           f'<input type="hidden" name="csrf" value="{h(ctx.csrf)}">'
           '<input type="text" name="ref" required maxlength="300" placeholder="Lot havolasini qo\'ying: etender, xarid, '
           'xarid tanlov/auksion yoki Hayot birja">'
           f'<button type="submit">{icon("next")}Ro\'yxatga qo\'shish</button></form>')
    cols = []
    for s in STAGES:
        cards = "".join(_card(ctx, it, now) for it in by_stage.get(s.key, []))
        cols.append(f'<section class="kcol{" done" if s.done else ""}" data-stage="{s.key}">'
                    f'<header><div><b>{h(s.label)}</b><small>{h(s.hint)}</small></div>'
                    f'<span class="n">{len(by_stage.get(s.key, []))}</span></header>'
                    f'{cards or "<div class=empty>Kartani shu yerga sudrang</div>"}</section>')
    note = ('<p class="sub">Lotni bosqichdan bosqichga sudrab o\'tkazing yoki kartadagi menyudan tanlang. '
            "Muddati o'tgan lotlarning natijasini bot har soatda saytdan o'zi tekshiradi: yutsak «Yutdik»ga, "
            "boshqa kompaniya yutsa «Yutqazdik»ga o'tkazadi va Telegram'ga yozadi. "
            "IT lotlarda «Qatnashaman» eslatmalarni yoqadi (savol muddati, zakalat, topshirishga 24 va 3 soat), "
            "«Qatnashmadim» — o'chiradi. Lotni bu yerga havola orqali, lot sahifasidagi «Qatnashaman» tugmasi yoki "
            "Telegram'dagi «📌 Qatnashamiz» bilan qo'shish mumkin.</p>")
    body = (f'<div class="stats">{stats}</div>{add}{note}'
            f'<div class="kanban" data-csrf="{h(ctx.csrf)}" data-base="{h(ctx.url("/board"))}">{"".join(cols)}</div>')
    return layout(ctx, "board", body, title="Qatnashaman", sub="Qatnashayotgan tenderlarim · bosqichlar bo'yicha")


def board_button(ctx: Ctx, ref: str, stage: str | None) -> str:
    """On a lot page: «Qatnashaman» (adds to the board) or where the lot already is on it."""
    if not ctx.admin:
        return ""
    if stage:
        return (f'<a class="btn ghost xs" href="{h(ctx.url("/board"))}">{icon("board")}'
                f'Ro\'yxatda: {h(stage_label(stage))}</a>')
    return (f'<form method="post" action="{h(ctx.url("/board/add"))}" style="display:inline">'
            f'<input type="hidden" name="csrf" value="{h(ctx.csrf)}"><input type="hidden" name="ref" value="{h(ref)}">'
            f'<input type="hidden" name="back" value="{h(ctx.here)}">'
            f'<button class="btn xs" type="submit">{icon("board")}Qatnashaman</button></form>')

