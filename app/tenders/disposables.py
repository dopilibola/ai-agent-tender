"""«Bir martalik idishlar» filter: supply lots for disposable tableware (одноразовая посуда).

Works like the IT keyword filter (same word-start matching, Uzbek Latin + Cyrillic + Russian), but on goods:
- a name matches when a "disposable" word stands near a tableware word ("Стакан бумажный одноразовый",
  "Bir martalik plastik qoshiq"), or it is a phrase that is always disposable ("qog'oz stakan");
- medical and laboratory disposables (petri dishes, urine containers, scalpels …) are rejected;
- the xarid sites list only a category, so the item lines of the lot card decide: disposable tableware must be
  at least half of the lot (by money), otherwise it is a mixed lot and not ours.
"""

from __future__ import annotations

import functools
import re
from collections.abc import Iterable

from app.tenders.filters import compile_term, normalize

NEAR_WORDS = 6  # words allowed between "bir martalik" and "idish"
MIN_SHARE = 0.5

_ONCE = ["bir martali", "бир мартали", "bir marta", "бир марта", "bir marotaba", "бир маротаба",
         "одноразов", "однораз", "однократн", "odnorazov", "odnarazov", "odnoraz", "disposable"]
_WARE = ["idish", "идиш", "посуд", "posud", "стакан", "stakan", "тарел", "tarel", "likop", "ликоп", "лаган",
         "lagan", "kosa$", "kosalar", "коса$", "косалар", "piyola", "пиёла", "пиала", "чашк", "миск", "бокал", "bokal",
         "рюмк", "фужер", "qoshiq", "қошиқ", "кошик", "ложк", "ложек", "ложеч", "vilka", "вилк", "вилок", "вилоч", "sanchqi",
         "санчқи", "pichoq", "пичоқ", "пичок", "нож$", "ножи$", "ножей$", "контейнер", "konteyner", "kontener",
         "ланч бокс", "ланчбокс", "lanch boks", "lunch box", "супниц", "салатник", "креманк", "трубочк", "соломинк",
         "размешивател", "столовые прибор", "столовых прибор"]
# Disposable by nature: no "bir martalik" needed.
_PHRASES = ["qog'oz stakan", "қоғоз стакан", "когоз стакан", "бумажные стакан", "бумажный стакан", "бумажных стакан",
            "стакан бумажн", "стаканы бумажн", "стаканчик бумажн", "стаканчики бумажн", "бумажный стаканчик",
            "бумажные стаканчик", "qog'oz tarel", "қоғоз тарел", "когоз тарел", "тарелка бумажн", "тарелки бумажн",
            "бумажные тарел", "бумажная тарел", "бумажных тарел", "qog'oz idish", "қоғоз идиш", "когоз идиш",
            "бумажная посуд", "посуда бумажн", "бумажной посуд", "plastik stakan", "пластик стакан", "plastik qoshiq",
            "пластик қошиқ", "пластик кошик", "ложка пластик", "ложки пластик", "ложка пластмасс", "ложки пластмасс",
            "plastik tarel", "пластик тарел", "ланч бокс", "ланчбокс", "lanch boks", "lunch box"]
_NOT = ["tibbiy", "тиббий", "медицин", "мед$", "стерил", "steril", "хирург", "xirurg", "jarroh", "жарроҳ", "жаррох",
        "лаборат", "laborat", "петри", "petri", "анализ", "analiz", "tahlil", "таҳлил", "тахлил", "моч$", "мочи",
        "siydik", "сийдик", "биоматериал", "биопроб", "гинеколог", "ginekolog", "кюрет", "шприц", "shprits", "фолькман",
        "мокрот", "кала$", "qon$", "қон$", "крови", "отход", "chiqindi", "чиқинди", "чикинди", "игл", "пробирк",
        "probirka", "диспенсер", "dispenser", "держател"]
_SERVICE = ["xizmat", "хизмат", "услуг", "кейтринг", "keytring", "ijara", "ижара", "аренд", "ремонт", "ta'mir", "таъмир"]


def _any_of(terms: list[str]) -> str:
    return "|".join(f"(?:{compile_term(t).pattern})" for t in terms)


_GAP = rf"(?:\s+\S+){{0,{NEAR_WORDS}}}?\s+"
_ONCE_RX = re.compile(_any_of(_ONCE))
_NEAR_RX = re.compile(f"(?:{_any_of(_ONCE)}){_GAP}(?:{_any_of(_WARE)})|(?:{_any_of(_WARE)}){_GAP}(?:{_any_of(_ONCE)})")
_PHRASE_RX = re.compile(_any_of(_PHRASES))
# Every phrase holds one of these: a plain substring test skips the big regex for almost every name.
_PHRASE_KEYS = ("стакан", "stakan", "тарел", "tarel", "посуд", "idish", "идиш", "қошиқ", "кошик", "qoshiq",
                "ложк", "ланч", "lanch", "lunch")
_NOT_RX = re.compile(_any_of(_NOT))
_SERVICE_RX = re.compile(_any_of(_SERVICE))

# xarid categories where disposable tableware is filed: their cards are read first.
_CATEGORY_RX = re.compile(_any_of(["резиновые и пластмассовые", "бумага и изделия", "изделия готовые прочие",
                                   "древесина и изделия"]))


@functools.lru_cache(maxsize=65536)
def is_disposable(text: str | None) -> bool:
    """Is this item name disposable tableware? (The same names come back on every page build: cached.)"""
    t = normalize(text or "")
    if _ONCE_RX.search(t):
        found = bool(_NEAR_RX.search(t) or _PHRASE_RX.search(t))
    else:
        found = any(k in t for k in _PHRASE_KEYS) and bool(_PHRASE_RX.search(t))
    return found and not _NOT_RX.search(t)


def title_matches(title: str) -> bool:
    """A supply lot named after disposable tableware (catering and other services are not sales)."""
    return is_disposable(title) and not _SERVICE_RX.search(normalize(title))


def likely_category(title: str) -> bool:
    return bool(_CATEGORY_RX.search(normalize(title)))


def items_match(items: Iterable[dict], description: str = "") -> list[str]:
    """Names of the disposable items of a lot (KV form {"n", "q", "p"}), or [] when the lot is not about them."""
    items = [i for i in items if i.get("n")]
    hits = [i for i in items if is_disposable(i["n"])]
    if not hits and len(items) == 1 and is_disposable(f"{items[0]['n']} {description}"[:600]):
        hits = items  # classifier name "Посуда столовая", the word «одноразовая» is in the properties
    if not hits:
        return []

    def cost(rows: list[dict]) -> float:
        return sum((i.get("p") or 0) * (i.get("q") or 1) for i in rows)

    total = cost(items)
    share = cost(hits) / total if total else len(hits) / len(items)
    return list(dict.fromkeys(i["n"] for i in hits)) if share >= MIN_SHARE else []
