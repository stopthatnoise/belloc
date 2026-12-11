"""Рэдактура кнігі: частка цалкам — рэдактару, які чытае толькі беларускі тэкст, і назад.

    python -X utf8 -m belloc book edit export <кніга> <частка…> [--force]   # → work/edit-<частка>.md
    #   … рэдактар правіць work/edit-<частка>.md (docs/book-editor-brief.md) …
    python -X utf8 -m belloc book edit apply  <кніга> <частка…> [--dry-run] # → translation/<частка>.md
                                                                            #   + work/edit-<частка>.changes.md

export капіюе translation/<частка>.md як ёсць (пазнакі, хэшы, зноскі; арыгінала там няма) і
запамінае, што запісаў (work/edit-<частка>.export.json). Рэдактар мяняе толькі тэкст пад
пазнакамі.

apply правярае ўсю частку і, калі хоць адна праўка ламае правіла, не пераносіць нічога:

  - блокі тыя ж і ў тым жа парадку, пазнакі (id і хэш арыгінала) не змененыя;
  - блок, у якім быў тэкст, не пусты: абзац выкідаць нельга — пераклад, а не новы твор;
  - від блока той жа (загаловак таго ж узроўню, выява, цытата);
  - зноскі аўтара і рэдактара тыя ж, зноскі перакладчыка не зніклі.

Зноскі аўтара і рэдактара застаюцца тыя ж; зноска перакладчыка можа з'явіцца (тлумачэнне з
тэксту — у зноску), але не знікнуць. Пасля пераносу work/edit-<частка>.md і .export.json
выдаляюцца: наступны export бярэ цяперашні тэкст.

Блок, які страціў больш за LOSS слоў, пераносіцца, але пазначаецца «скарочана» — яго
правяраюць першым. Блокі, якія пасля export змянілі ў translation/, не перазапісваюцца
(паведамленне). Справаздача work/edit-<частка>.changes.md — змененыя блокі (было → стала):
па ёй другі агент правярае дакладнасць па арыгінале толькі там, дзе тэкст змяніўся.
"""
from __future__ import annotations

import json
import os
import re

from belloc import book as books
from belloc import documents

LOSS = 0.3                       # доля слоў, страта якой пазначаецца «скарочана»
MARKER = re.compile(r"^<!--.*?-->", re.S)
NOTE_LABEL = re.compile(r"\[\^([^\]]+)\](?!:)")


def _say(msg: str = ""):
    print(msg)


def _read(path: str) -> str:
    with open(path, encoding="utf-8") as f:
        return f.read()


def _write(path: str, text: str):
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        f.write(text)


def edit_path(book: books.Book, uid: str, suffix: str = ".md") -> str:
    return book.local_path("work", f"edit-{uid}{suffix}")


def _chunks(text: str) -> tuple[str, dict[str, str]]:
    text, sp = documents.spans(text)
    return text, {i: text[s:e] for i, s, e in sp}


def _words(block) -> int:
    return len(" ".join([block.body, *(n.text for n in block.notes)]).split())


def _labels(block, kinds=("author", "editor", "translator")) -> list[str]:
    """Меткі зносак гэтых відаў: азначэнні і спасылкі ў тэксце (спасылка без азначэння — таксама)."""
    own = {n.label for n in block.notes if n.kind not in kinds}
    return sorted([n.label for n in block.notes if n.kind in kinds]
                  + [x for x in NOTE_LABEL.findall(block.body) if x not in own])


def _units(book: books.Book, units: list[str]) -> list[str]:
    known = [u["id"] for u in book.units]
    bad = [u for u in units if u not in known]
    if bad or not units:
        raise SystemExit(f"book edit: пазначце часткі з book.json ({', '.join(known)})"
                         + (f"; няма такіх: {', '.join(bad)}" if bad else ""))
    return units


def export(book: books.Book, units: list[str], force: bool = False) -> int:
    for uid in _units(book, units):
        src, out = book.translation(uid), edit_path(book, uid)
        if not os.path.isfile(src):
            raise SystemExit(f"няма {src}")
        if os.path.exists(out) and not force:
            _say(f"{uid}: {out} ужо ёсць — не перазапісваю (--force)")
            continue
        text = _read(src)
        try:
            blocks = documents.parse(text)
        except documents.DocumentError as e:
            raise SystemExit(f"{src}: {e}") from None
        empty = [b.id for b in blocks if not b.body]
        _write(out, text)
        _, chunks = _chunks(text)
        _write(edit_path(book, uid, ".export.json"),
               json.dumps({"unit": uid, "blocks": chunks}, ensure_ascii=False, indent=1) + "\n")
        _say(f"{uid}: {len(blocks)} блокаў, {sum(_words(b) for b in blocks)} слоў → {out}"
             + (f" (без перакладу: {len(empty)} — спачатку пераклад)" if empty else ""))
    return 0


def _problems(old: list, new: list) -> list[str]:
    """Што ў праўцы рэдактара парушае правілы (пустая — можна пераносіць)."""
    out = []
    old_ids, new_ids = [b.id for b in old], [b.id for b in new]
    if old_ids != new_ids:
        gone = [i for i in old_ids if i not in new_ids]
        extra = [i for i in new_ids if i not in old_ids]
        out.append("блокі змяніліся: " + "; ".join(filter(None, [
            f"зніклі {', '.join(gone[:8])}" if gone else "",
            f"новыя {', '.join(extra[:8])}" if extra else "",
            "іншы парадак" if not gone and not extra else ""])))
        return out
    for a, b in zip(old, new):
        if a.orig_hash != b.orig_hash or a.anchor != b.anchor:
            out.append(f"{a.id}: пазнака змянілася — пазнакі не мяняюцца")
        if a.body and not b.body:
            out.append(f"{a.id}: блок пусты — абзацы не выкідаюцца")
        if a.body and b.body and (a.kind, a.level) != (b.kind, b.level):
            out.append(f"{a.id}: від блока {a.kind}{a.level or ''} → {b.kind}{b.level or ''}")
        # зноскі аўтара і рэдактара — тыя ж; свая зноска перакладчыка можа з'явіцца (тлумачэнне
        # з тэксту — у зноску), але не знікнуць
        kept = ("author", "editor")
        if _labels(a, kept) != _labels(b, kept):
            out.append(f"{a.id}: зноскі {', '.join(_labels(a, kept)) or '—'} → {', '.join(_labels(b, kept)) or '—'}")
        lost = sorted({n.label for n in a.notes if n.kind == "translator"} - {n.label for n in b.notes})
        if lost:
            out.append(f"{a.id}: знікла зноска перакладчыка {', '.join(lost)}")
    return out


def apply(book: books.Book, units: list[str], dry_run: bool = False) -> int:
    code = 0
    for uid in _units(book, units):
        path, snap_path = edit_path(book, uid), edit_path(book, uid, ".export.json")
        if not os.path.isfile(path) or not os.path.isfile(snap_path):
            raise SystemExit(f"няма {path} або {snap_path} — спачатку `belloc book edit export {book.id} {uid}`")
        if not os.path.isfile(book.translation(uid)):
            raise SystemExit(f"няма {book.translation(uid)}")
        snap = json.loads(_read(snap_path))["blocks"]
        try:
            ftext = "".join(snap[i] for i in snap)
            old = documents.parse(ftext)
            etext, echunks = _chunks(_read(path))
            new = documents.parse(etext)
            ttext, tchunks = _chunks(_read(book.translation(uid)))
            documents.parse(ttext)
        except documents.DocumentError as e:
            raise SystemExit(f"{uid}: {e}") from None
        bad = _problems(old, new)
        if bad:
            _say(f"{uid}: праўкі не перанесены — {len(bad)} парушэнняў (docs/book-editor-brief.md):\n  "
                 + "\n  ".join(bad))
            code = 1
            continue
        result = dict(tchunks)
        report, changed, short, skipped = [], 0, 0, 0
        for a, b in zip(old, new):
            before, after = snap[a.id].strip("\n"), echunks[b.id].strip("\n")
            if before == after:
                continue
            if b.id not in tchunks or tchunks[b.id].strip("\n") != before:
                _say(f"  {uid}: {b.id} — у translation/ блок змянілі пасля export, прапушчана")
                skipped += 1
                continue
            tail = tchunks[b.id][len(tchunks[b.id].rstrip("\n")):] or "\n"
            result[b.id] = after + tail
            changed += 1
            wa, wb = _words(a), _words(b)
            cut = wa and (wa - wb) / wa > LOSS
            short += bool(cut)
            report += [f"## {uid}/{b.id} — {wa} → {wb} слоў" + (" — **скарочана**" if cut else ""), "",
                       "Было:", "", MARKER.sub("", before).strip(), "", "Стала:", "",
                       MARKER.sub("", after).strip(), ""]
        _say(f"{uid}: змененых блокаў {changed}, з іх скарочаных больш чым на {LOSS:.0%}: {short}; "
             f"прапушчана {skipped}")
        if not changed:
            continue
        _, spans = documents.spans(ttext)
        first = min(s for _, s, _ in spans)
        out = ttext[:first] + "".join(result[i] for i, _, _ in sorted(spans, key=lambda x: x[1]))
        try:
            documents.parse(out)
        except documents.DocumentError as e:
            _say(f"{uid}: пасля пераносу не разбіраецца — не запісана: {e}")
            code = 1
            continue
        if dry_run:
            _say("  (--dry-run: нічога не запісана)")
            continue
        _write(book.translation(uid), out)
        rep = edit_path(book, uid, ".changes.md")
        _write(rep, f"# Рэдактура {uid}: змененыя блокі\n\nДакладнасць правяраецца па арыгінале толькі "
                    f"тут: ці не згублены і не дададзены сэнс, вобраз, жарт, алюзія. «Скарочана» — першым.\n\n"
               + "\n".join(report))
        os.remove(path)                    # праўкі перанесены: наступны export — з цяперашняга тэксту
        os.remove(snap_path)
        _say(f"  → {book.translation(uid)}; справаздача → {rep}")
    return code
