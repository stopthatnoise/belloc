"""Пераклад дакумента: праверка пары «арыгінал — пераклад» і пары для лінтэра.

Пераклад — той жа Markdown з пазнакамі блокаў (гл. documents), без якароў.
Праверкі (check):

  памылкі     — блок арыгінала без перакладу, лішні блок, іншы парадак;
                пусты пераклад; іншы від блока (загаловак іншага ўзроўню,
                выява, табліца, цытата); зноска арыгінала не перакладзена;
                зноска, якой няма ў арыгінале, без «Зноска перакладчыка»;
                пры некалькіх відах зносак у кнізе — зноска без сваёй меткі;
                праблемы самога файла (documents.problems: зноскі, alt выяў)
  папярэджанні — арыгінал змяніўся пасля перакладу (хэш у пазнацы);
                тэкст скапіяваны з арыгінала без перакладу (акрамя
                рымскіх лічбаў раздзелаў: «II» застаецца «II»)

pairs() дае пары тэксту для лінтэра belloc: блокі і зноскі — пары
(арыгінал → пераклад, з праверкай гласарыя), зноскі перакладчыка — асобна.
"""
from __future__ import annotations

import re
from dataclasses import dataclass

from belloc.documents import NOTE_MARKS, Block, note_kind, problems

HASH_LEN = 8


@dataclass
class Finding:
    level: str        # error | warning
    block: str        # ідэнтыфікатар блока (або «» для ўсяго файла)
    message: str

    def __str__(self):
        where = f"{self.block}: " if self.block else ""
        return f"{where}{self.message}"


def short_hash(block: Block) -> str:
    return block.hash[:HASH_LEN]


def skeleton(source: list[Block]) -> list[Block]:
    """Нарыхтоўка перакладу: тыя ж блокі з хэшам арыгінала, тэкст пусты."""
    return [Block(b.id, "", "", [], 0, short_hash(b)) for b in source]


def stamp(source: list[Block], translation: list[Block], ids: set[str] | None = None) -> int:
    """Ставіць у пазнакі перакладу хэш арыгінала.

    Без ids — толькі перакладзеным блокам, у якіх хэша яшчэ няма: стары хэш
    (арыгінал змяніўся) застаецца, пакуль блок не пераглядзелі. ids — блокі,
    якія пераглядзелі: ім хэш абнаўляецца. Вяртае колькасць зменаў.
    """
    by_id = {b.id: b for b in source}
    changed = 0
    for t in translation:
        s = by_id.get(t.id)
        if s is None or not (t.body or t.notes) or t.orig_hash == short_hash(s):
            continue
        if (t.id in ids) if ids is not None else not t.orig_hash:
            t.orig_hash = short_hash(s)
            changed += 1
    return changed


def _kind_signature(b: Block) -> tuple:
    if b.kind == "heading":
        return ("heading", b.level)
    return (b.kind,)


ROMAN = re.compile(r"[IVXLCDM]+\.?")


def _has_letters(text: str) -> bool:
    return any(ch.isalpha() for ch in text)


def _needs_translation(text: str) -> bool:
    """Ці мусіць тэкст змяніцца ў перакладзе: рымская лічба раздзела (II, IV.) — не мусіць."""
    return _has_letters(text) and not ROMAN.fullmatch(text.strip())


def note_kinds(source: list[Block], translation: list[Block], kinds: dict[str, str],
               marks: dict[str, str]) -> set[str]:
    """Віды зносак у пары: арыгінала (па kinds) і перакладчыка (у перакладзе)."""
    found = {kinds.get(n.label, "author") for b in source for n in b.notes}
    src_labels = {n.label for b in source for n in b.notes}
    if any(n.label not in src_labels for b in translation for n in b.notes):
        found.add("translator")
    return found


def check(source: list[Block], translation: list[Block],
          kinds: dict[str, str] | None = None, marks: dict[str, str] | None = None,
          book_kinds: set[str] | None = None) -> list[Finding]:
    """Праверкі пары.

    kinds — від зноскі арыгінала па метцы (па змаўчанні аўтарская); marks —
    меткі відаў («Зноска перакладчыка» …), можна задаць свае; book_kinds — віды
    зносак ва ўсёй кнізе (па змаўчанні — у гэтай пары). Калі відаў больш за
    адзін, кожная зноска арыгінала пачынаецца з меткі свайго віду.
    """
    kinds = kinds or {}
    marks = {**NOTE_MARKS, **(marks or {})}
    if book_kinds is None:
        book_kinds = note_kinds(source, translation, kinds, marks)
    out: list[Finding] = []
    src_ids = [b.id for b in source]
    dst_ids = [b.id for b in translation]
    src_by_id = {b.id: b for b in source}
    for i in [x for x in src_ids if x not in set(dst_ids)]:
        out.append(Finding("error", i, "няма перакладу блока"))
    for i in [x for x in dst_ids if x not in src_by_id]:
        out.append(Finding("error", i, "блока няма ў арыгінале"))
    common = [x for x in dst_ids if x in src_by_id]
    if common != [x for x in src_ids if x in set(dst_ids)]:
        out.append(Finding("error", "", "блокі перакладу ідуць не ў парадку арыгінала"))

    empty = set()
    for t in translation:
        s = src_by_id.get(t.id)
        if s is None:
            continue
        if not t.body and s.body:
            out.append(Finding("error", t.id, "пусты пераклад"))
            empty.add(t.id)
        elif t.body and not s.body:
            out.append(Finding("error", t.id, "у арыгінале ў блоку толькі зноскі — тэкст перанясі ў іншы блок"))
        elif t.body and _kind_signature(t) != _kind_signature(s):
            out.append(Finding("error", t.id, f"від блока «{' '.join(map(str, _kind_signature(t)))}», "
                                              f"а ў арыгінале «{' '.join(map(str, _kind_signature(s)))}»"))
        dst_notes = {n.label: n for n in t.notes}
        for n in s.notes:
            if n.label not in dst_notes:
                if t.id not in empty:
                    out.append(Finding("error", t.id, f"зноска арыгінала [^{n.label}] не перакладзена"))
                continue
            got = dst_notes[n.label].text
            mark = marks.get(kinds.get(n.label, "author"))
            if len(book_kinds) > 1 and mark and not got.startswith(mark):
                out.append(Finding("error", t.id, f"зноска [^{n.label}] мусіць пачынацца з «{mark}»"))
            if got == n.text and _has_letters(n.text):
                out.append(Finding("warning", t.id, f"зноска [^{n.label}] без перакладу"))
        src_labels = {n.label for n in s.notes}
        for n in t.notes:
            if n.label not in src_labels and note_kind(n.text, marks) != "translator":
                out.append(Finding("error", t.id, f"зноска [^{n.label}] не з арыгінала — "
                                                  f"пачні яе з «{marks['translator']}»"))
        if t.orig_hash and t.orig_hash != short_hash(s):
            out.append(Finding("warning", t.id, "арыгінал змяніўся пасля перакладу — правер блок"))
        if t.body and t.text == s.text and _needs_translation(s.text) and s.kind != "image":
            out.append(Finding("warning", t.id, "тэкст арыгінала без перакладу"))
    for msg in problems(translation):
        block, _, text = msg.partition(": ")
        if block in empty and text == "пусты блок":
            continue
        out.append(Finding("error", block, text))
    return out


# Пары для лінтэра — JSON-аб'ект «арыгінал → пераклад», дзе ключ не паўтараецца.
# Калі адзін тэкст арыгінала перакладзены ў некалькіх блоках, наступныя ключы
# атрымліваюць нябачны WORD JOINER на канцы: лінтэр правярае кожны пераклад.
_SEP = "⁠"


def _put(paired: dict[str, str], key: str, value: str):
    while key in paired and paired[key] != value:
        key += _SEP
    paired[key] = value


def pairs(source: list[Block], translation: list[Block], unit: str = "") -> tuple[dict, dict]:
    """(пары арыгінал → пераклад, тэксты без пары {ключ → тэкст}) для лінтэра.

    Без пары — зноскі перакладчыка і апісанні выяў, у якіх няма alt у арыгінале.
    """
    src_by_id = {b.id: b for b in source}
    paired: dict[str, str] = {}
    mono: dict[str, str] = {}
    prefix = f"{unit}/" if unit else ""
    for t in translation:
        s = src_by_id.get(t.id)
        if s is None:
            continue
        if t.body and s.body:
            if s.kind == "image":
                alt = t.image[0] if t.image else t.text
                if s.image[0] and alt:
                    _put(paired, s.image[0], alt)
                elif alt:
                    mono[f"{prefix}{t.id}/alt"] = alt
            elif s.text and t.text:
                _put(paired, s.text, t.text)
        src_notes = {n.label: n for n in s.notes}
        for n in t.notes:
            if n.label in src_notes and src_notes[n.label].text:
                _put(paired, _plain_note(src_notes[n.label].text), _plain_note(n.text))
            elif n.text:
                mono[f"{prefix}{t.id}/^{n.label}"] = _plain_note(n.text)
    return paired, mono


def _plain_note(text: str) -> str:
    from belloc.documents import plain
    return plain(re.sub(r"\s*\n\s*", " ", text))
