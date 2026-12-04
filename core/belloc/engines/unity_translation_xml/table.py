"""Табліца перакладу Mobius (Outer Wilds): XML `TranslationTable_XML` у TextAsset.

Гульня (TextTranslation.SetLanguage) грузіць `Resources/Translation/<ENG|RUS|TUR…>/Translation`
і чытае праз XmlDocument тры секцыі:

  <entry><key>…</key><value>…</value></entry>                       — дыялогі, номаі, надпісы
  <table_shipLog><TranslationTableEntry><key>…</key><value>…</value>  — бартавы журнал
  <table_ui><TranslationTableEntryUI><key>лік</key><value>…</value>    — інтэрфейс

Ключ — InnerText элемента `key` (англійскі тэкст, з прабеламі і табамі па краях, як у
сыходных XML дыялогаў і номаі), значэнне — InnerText `value`; дубль ключа — бярэцца
апошні. Таму табліца правіцца на ўзроўні тэксту: сыры `key` застаецца байт у байт,
мяняецца толькі змесціва `value`, прабелы па яго краях захоўваюцца.

Публічны ключ радка — хэш тэксту ключа (key_hash): тэкст гульні ў рэпазіторый не
трапляе; у секцыі ui ключ — лік, ён ідзе як ёсць.
"""
from __future__ import annotations

import hashlib
import html
import re
from xml.sax.saxutils import escape

SECTIONS = ("entry", "shipLog", "ui")
_BLOCK = re.compile(r"<(entry|TranslationTableEntry|TranslationTableEntryUI)>(.*?)</\1>", re.S)
_FIELD = {f: re.compile(rf"<{f}>(.*?)</{f}>|<{f}\s*/>", re.S) for f in ("key", "value")}
_SECTION = {"entry": "entry", "TranslationTableEntry": "shipLog", "TranslationTableEntryUI": "ui"}


def key_hash(key: str) -> str:
    """Публічны ключ радка: у гульні ключ — англійскі тэкст, а ён не публікуецца."""
    return hashlib.sha256(key.encode("utf-8")).hexdigest()[:16]


def unescape(raw: str) -> str:
    """InnerText: сутнасці XML → знакі (CDATA ў табліцах гульні няма)."""
    if "<![CDATA[" in raw:
        raise ValueError("CDATA у табліцы — не падтрымліваецца")
    return html.unescape(raw)


def public_key(section: str, key: str) -> str:
    return key.strip() if section == "ui" else key_hash(key)


def entries(text: str):
    """[(секцыя, ключ, значэнне, (пачатак, канец) змесціва value або None для <value/>,
    пазіцыя самога элемента value)] у парадку файла."""
    out = []
    for m in _BLOCK.finditer(text):
        section = _SECTION[m.group(1)]
        body, base = m.group(2), m.start(2)
        k, v = _FIELD["key"].search(body), _FIELD["value"].search(body)
        if not k or not v:
            raise ValueError(f"запіс без key/value каля {m.start()}")
        key = unescape(k.group(1) or "")
        if v.group(1) is None:
            out.append((section, key, "", None, (base + v.start(), base + v.end())))
        else:
            out.append((section, key, unescape(v.group(1)), (base + v.start(1), base + v.end(1)),
                        (base + v.start(), base + v.end())))
    return out


def read(text: str) -> dict[str, dict[str, tuple[str, str]]]:
    """{секцыя: {публічны ключ: (ключ гульні, значэнне)}}; пры дублі — апошні, як у гульні."""
    res: dict[str, dict] = {s: {} for s in SECTIONS}
    for section, key, value, _, _ in entries(text):
        res[section][public_key(section, key)] = (key, value)
    return res


def _edges(s: str) -> tuple[str, str]:
    core = s.strip()
    if not core:
        return s, ""
    i = s.index(core)
    return s[:i], s[i + len(core):]


def patch(text: str, tr: dict[str, dict[str, str]]) -> tuple[str, int, set[tuple[str, str]]]:
    """Табліца, дзе value — наш тэкст (tr: {секцыя: {публічны ключ: bel}}); прабелы па
    краях арыгінальнага value застаюцца. Вяртае (тэкст, колькі value, ужытыя ключы)."""
    parts, pos, n, seen = [], 0, 0, set()
    for section, key, value, span, elem in entries(text):
        k = public_key(section, key)
        bel = tr.get(section, {}).get(k)
        if not bel:
            continue
        seen.add((section, k))
        lead, trail = _edges(value)
        body = escape(lead) + escape(bel.replace("\r\n", "\n").replace("\r", "\n")) + escape(trail)
        if span is None:
            parts += [text[pos:elem[0]], f"<value>{body}</value>"]
            pos = elem[1]
        else:
            parts += [text[pos:span[0]], body]
            pos = span[1]
        n += 1
    parts.append(text[pos:])
    return "".join(parts), n, seen
