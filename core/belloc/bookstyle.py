"""Сігналы стылю кнігі: `python -X utf8 -m belloc book style <кніга> [--top N]`.

Сігнал, а не ацэнка: лічбы паказваюць, дзе пераклад, магчыма, паўтарае сінтаксіс
арыгінала або тлумачыць сам сябе, — чытае і вырашае рэдактар (docs/new-book.md, крокі 5–6).
Для кожнай часткі (і пачкі з batches.json, калі ён ёсць) — пераклад побач з арыгіналам:

    слоў       слоў у тэксце блокаў (без загалоўкаў, выяў, табліц і зносак)
    сказ       сярэдняя даўжыня сказа ў словах; «чакана» — сказ арыгінала × (слоў перакладу /
               слоў арыгінала): пераклад даўжэйшы — склейвае сказы або дадае ўстаўкі; роўны —
               хутчэй за ўсё паўтарае сінтаксіс арыгінала (гэта не мэта: мэта — беларускі сказ)
    >40        доля сказаў, даўжэйшых за 40 слоў
    :  ( )  ;  на 1000 слоў — калі ў перакладзе столькі ж, колькі ў арыгінале, пунктуацыя
               хутчэй за ўсё скапіяваная знак у знак
    —          працяжнікі ўнутры абзаца на 1000 слоў (рэпліка дыялогу «— » у пачатку не лічыцца)
    —…—        сказы з парай працяжнікаў — устаўка-тлумачэнне ў сказе

«↑» — вышэй за арыенцір беларускай прозы (MEAN, LONG_SHARE, PER_1000 ніжэй; для знакаў — калі
яшчэ і не ніжэй за 70 % арыгінала, г. зн. скапіявана або дададзена). Арыенціры — з адной
кнігі, удакладняюцца з новымі.

У канцы — самыя доўгія сказы перакладу з блокам (`ch02/p69`): з іх рэдактар пачынае.
Справаздача — і ў local/books/<кніга>/build/style.md (там тэкст перакладу, не арыгінала).
"""
from __future__ import annotations

import os
import re
import statistics

from belloc import book as books
from belloc import documents

LONG = 40
WORD = re.compile(r"\w+(?:[’'-]\w+)*")
SENTENCE_END = re.compile(r"[.!?…]+[»“”\"״)]*\s+")
NOTE_REF = re.compile(r"\[\^[^\]]+\]")
INNER_DASH = re.compile(r"(?<=\S)[  ]—(?=\s)")


def _text(block) -> str:
    """Тэкст абзаца ці цытаты без метак зносак і разметкі Markdown; загалоўкі, выявы, табліцы — ''."""
    if block.kind not in ("paragraph", "quote"):
        return ""
    t = NOTE_REF.sub("", block.body)
    t = re.sub(r"^>\s?", "", t, flags=re.M)
    return re.sub(r"[*_`]", "", t)


def sentences(text: str) -> list[str]:
    """Сказы: канец — . ! ? … (з двукоссем ці дужкай за імі) і прабел, калі далей не малая
    літара і не працяжнік («„Дзе?“ — спытаў ён» — адзін сказ). У пісьме без вялікіх літар
    (іўрыт) — кожны такі знак."""
    out = []
    for para in text.split("\n\n"):
        para = " ".join(para.split())
        start = 0
        for m in SENTENCE_END.finditer(para):
            nxt = para[m.end():m.end() + 1]
            if nxt.islower() or nxt in "—–-":
                continue
            out.append(para[start:m.end()].strip())
            start = m.end()
        out.append(para[start:].strip())
    return [s for s in out if WORD.search(s)]


def signals(texts: list[str]) -> dict:
    t = "\n\n".join(x for x in texts if x)
    sents = sentences(t)
    lens = [len(WORD.findall(s)) for s in sents]
    words = sum(lens)
    k = 1000 / words if words else 0
    return {
        "words": words,
        "sentences": len(sents),
        "mean": statistics.mean(lens) if lens else 0.0,
        "long": sum(n > LONG for n in lens) / len(lens) * 100 if lens else 0.0,
        "colon": (t.count(":") + t.count("׃")) * k,
        "bracket": t.count("(") * k,
        "semicolon": t.count(";") * k,
        "dash": len(INNER_DASH.findall(t)) * k,
        "pair": sum(len(INNER_DASH.findall(s)) >= 2 for s in sents) * k,
    }


# Арыенціры беларускай мастацкай прозы — не норма, а мяжа, за якой варта зірнуць (↑).
# Адкуль: «Маё мястэчка Моталь», 2026-12: чытачка знайшла пераклад цяжкім пры сказе 18,6 слова,
# 6,6 % сказаў > 40, 18 двукроп'ях і 30 працяжніках на 1000 слоў; лёгкі для яе тэкст меў 11 / 0,2 % / 3 / 7.
MEAN = 14.0                     # сярэдні сказ, слоў
LONG_SHARE = 2.0                # % сказаў > LONG
PER_1000 = {"colon": 6.0, "bracket": 2.0, "semicolon": 3.0, "dash": 12.0, "pair": 2.0}


def _flag(key: str, tr: dict, src: dict | None) -> str:
    """↑ — вышэй за арыенцір (і, калі ёсць арыгінал, не ніжэй за яго: скапіявана або дададзена)."""
    v = tr[key]
    if key == "mean":
        return " ↑" if v > MEAN else ""
    if key == "long":
        return " ↑" if v > LONG_SHARE else ""
    if v <= PER_1000[key]:
        return ""
    return " ↑" if src is None or key == "pair" or v >= src[key] * 0.7 else ""


def _row(name: str, tr: dict, src: dict | None) -> list[str]:
    def pair(key, fmt="{:.1f}"):
        a = fmt.format(tr[key]) + ("" if key == "words" else _flag(key, tr, src))
        return f"{a} / {fmt.format(src[key])}" if src else a

    expected = ""
    if src and src["words"] and src["mean"]:
        expected = f"{src['mean'] * tr['words'] / src['words']:.1f}"
    return [name, pair("words", "{:.0f}"), f"{tr['mean']:.1f}{_flag('mean', tr, src)}", expected,
            f"{tr['long']:.1f} %{_flag('long', tr, src)}",
            pair("colon"), pair("bracket"), pair("semicolon"), pair("dash"), f"{tr['pair']:.1f}{_flag('pair', tr, src)}"]


HEAD = ["", "слоў (пер. / арыг.)", "сказ", "чакана", ">40", ":", "( )", ";", "—", "—…—"]


def _table(rows: list[list[str]]) -> list[str]:
    out = ["| " + " | ".join(HEAD) + " |", "|" + " --- |" * len(HEAD)]
    return out + ["| " + " | ".join(r) + " |" for r in rows]


def _load(path: str) -> list | None:
    if not os.path.isfile(path):
        return None
    try:
        return documents.load(path)
    except documents.DocumentError as e:
        print(f"  {path}: не разбіраецца, прапушчана — {e} [папярэджанне]")
        return None


def run(book: books.Book, top: int = 15) -> int:
    rows, longest = [], []
    all_tr, all_src = [], []
    groups: list[tuple[str, str, set[str] | None]] = [(u["id"], u["id"], None) for u in book.units]
    if os.path.exists(book.path("batches.json")):
        from belloc import bookbatch
        try:
            groups += [(name, uid, set(ids)) for name, (uid, ids) in bookbatch.assign(book).items()
                       if name != uid]                                # пачка = уся частка: радок ужо ёсць
        except (SystemExit, documents.DocumentError) as e:
            print(f"  batches.json: {e} — па пачках не лічу [папярэджанне]")
    cache: dict[str, tuple[list | None, list | None]] = {}
    for name, uid, ids in groups:
        if uid not in cache:
            cache[uid] = (_load(book.translation(uid)), _load(book.source(uid)))
        tr, src = cache[uid]
        if not tr:
            continue
        tr_b = [b for b in tr if ids is None or b.id in ids]
        src_b = [b for b in src or [] if ids is None or b.id in ids]
        tr_t = [_text(b) for b in tr_b if b.body]                     # толькі перакладзеныя блокі
        done = {b.id for b in tr_b if b.body}
        src_t = [_text(b) for b in src_b if b.id in done]
        if not any(tr_t):
            continue
        rows.append(_row(name, signals(tr_t), signals(src_t) if any(src_t) else None))
        if ids is None:
            all_tr += tr_t
            all_src += src_t
            for b in tr_b:
                for s in sentences(_text(b)):
                    longest.append((len(WORD.findall(s)), f"{uid}/{b.id}", s))
    if not rows:
        print("няма перакладзенага тэксту")
        return 1
    rows.append(_row("**усё**", signals(all_tr), signals(all_src) if any(all_src) else None))
    longest.sort(key=lambda x: -x[0])
    lines = [f"# Сігналы стылю: {book.title}", "",
             "Сігнал, а не ацэнка (docstring core/belloc/bookstyle.py). Праз «/» — пераклад / арыгінал; "
             "«↑» — вышэй за арыенцір (MEAN, LONG_SHARE, PER_1000 у bookstyle.py).", "", *_table(rows), "",
             f"## Самыя доўгія сказы (больш за {LONG} слоў: "
             f"{sum(n > LONG for n, _, _ in longest)} з {len(longest)})", ""]
    lines += [f"- `{where}` — {n} слоў: {s}" for n, where, s in longest[:top]]
    report = "\n".join(lines) + "\n"
    os.makedirs(book.build, exist_ok=True)
    path = os.path.join(book.build, "style.md")
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        f.write(report)
    print("\n".join(_table(rows)))
    print(f"\nсамыя доўгія сказы і табліца → {path}")
    return 0
