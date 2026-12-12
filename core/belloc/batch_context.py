"""Даведнік для пачкі: толькі тое з гласарыя, рашэнняў і ўжо перакладзенага, што ёсць у пачцы.

Агент, які перакладае пачку, павінен трымацца гласарыя, рашэнняў папярэдніх пачак
(work/*.terms.md) і таго, як ужо перакладзены такія самыя радкі. Чытаць усё гэта цалкам
дорага (у CK3 — сотні кілабайт) і растуць яны з кожнай пачкай; кожны агент рабіў гэта
нанова. `batch context` адзін раз праходзіць па арыгінале пачкі і збірае ў
local/<гульня>/build/context-<пачка>.md толькі тое, што ў ім сустракаецца:

  1. гласарый (усе слаі) — запісы, чый арыгінал ёсць у тэксце пачкі;
  2. рашэнні з work/*.terms.md іншых пачак — радкі табліц, чый першы слупок ёсць у тэксце;
  3. радкі пачкі, чый арыгінал ужо перакладзены (translation/ і work/) — гатовы пераклад;
  4. кароткія (да 4 слоў) перакладзеныя радкі, што сустракаюцца ў тэксце, — як іх
     пераклалі; некалькі розных перакладаў — пазнака, каб выбраць адзін;
  5. dicts/wikipedia.json — назвы, што ёсць у тэксце.

Супадзенне — па словах без уліку рэгістра (`holy_war` у разметцы = «holy war»), для
апошняга слова — і з канчаткам -s/-es (мн. лік).

    python -m belloc batch context <гульня> <пачка>…

Файл мае тэкст гульні (кароткія арыгіналы) — ён толькі лакальны, як work/.
"""
from __future__ import annotations

import glob
import os
import re
from collections import Counter, defaultdict

from . import glossary, tables
from .config import Loc

WORD = re.compile(r"[^\W_]+(?:['’][^\W_]+)*")
MAX_N = 4                       # самы доўгі тэрмін, які шукаем, — у словах
SHORT_LIMIT = 300               # колькі кароткіх радкоў паказваць
CELL = 160                      # абразаць доўгія ячэйкі terms.md
# службовыя словы: самі па сабе — не тэрміны («the», «your» у гласарыі ці ў перакладзеным)
STOP = set("""a an the and or nor but of to in on at by for with from into onto over under as
is are be been was were am do does did has have had will would can could may might shall should
not no yes all any some each every both either neither more most less least very only just also
this that these those it its i me my mine you your yours he him his she her hers we us our
they them their theirs who whom whose which what when where why how if then than so too up down
out off here there now""".split())


def words(text: str) -> list[str]:
    return [w.casefold() for w in WORD.findall(text.replace("_", " "))]


class Index:
    """Словы і словазлучэнні (да MAX_N) тэксту пачкі з колькасцю."""

    def __init__(self, texts: list[str]):
        self.grams: Counter = Counter()
        for t in texts:
            ws = words(t)
            for n in range(1, MAX_N + 1):
                for i in range(len(ws) - n + 1):
                    self.grams[tuple(ws[i:i + n])] += 1

    def count(self, term: str) -> int:
        ws = tuple(words(term))
        if not ws or len(ws) > MAX_N:
            return 0
        n = self.grams.get(ws, 0)
        last = ws[-1]
        for end in ("s", "es"):
            n += self.grams.get(ws[:-1] + (last + end,), 0)
        if last.endswith("y"):
            n += self.grams.get(ws[:-1] + (last[:-1] + "ies",), 0)
        return n


def _is_term(term: str) -> bool:
    """Ці варта шукаць: ёсць літары і не адно кароткае слова (a, of…)."""
    ws = words(term)
    return (bool(ws) and len(ws) <= MAX_N and (len(ws) > 1 or len(ws[0]) >= 3)
            and not all(w in STOP for w in ws))


def glossary_hits(loc: Loc, idx: Index) -> list[tuple]:
    if not loc.glossaries:
        return []
    data = glossary.load_layers(loc.glossaries)
    hits = []
    for section, entries in glossary.sections(data):
        for en, e in entries.items():
            if not isinstance(e, dict) or not _is_term(en):
                continue
            n = idx.count(en)
            if n:
                hits.append((en, e, section, n))
    hits.sort(key=lambda h: (-h[3], h[0].casefold()))
    return hits


def _cells(line: str) -> list[str]:
    line = line.strip()
    if not (line.startswith("|") and line.endswith("|")):
        return []
    return [c.strip() for c in re.split(r"(?<!\\)\|", line[1:-1])]


def _terms_variants(cell: str) -> list[str]:
    """Першы слупок terms.md: «Name (заўвага)», «A / B», `ключ` — што шукаць у тэксце."""
    cell = re.sub(r"`[^`]*`", " ", cell)
    cell = re.sub(r"\([^)]*\)", " ", cell)
    out = []
    for part in re.split(r"\s*(?:/|;|,|\bі\b|\band\b)\s*", cell):
        part = part.strip(" *«»\"'—-")
        if _is_term(part):
            out.append(part)
    return out


def terms_hits(loc: Loc, name: str, idx: Index) -> list[tuple]:
    hits = []
    for path in sorted(glob.glob(os.path.join(loc.work, "*.terms.md"))):
        other = os.path.basename(path)[:-len(".terms.md")]
        if other == name:
            continue
        with open(path, encoding="utf-8") as f:
            for line in f:
                cells = _cells(line)
                if len(cells) < 2 or set(cells[0]) <= set("-: ") or cells[0] in ("арыгінал", "original"):
                    continue
                n = sum(idx.count(v) for v in _terms_variants(cells[0]))
                if n:
                    hits.append((cells, other, n))
    hits.sort(key=lambda h: (-h[2], h[0][0].casefold()))
    return hits


def known(loc: Loc, name: str) -> dict[str, Counter]:
    """{арыгінал: Counter((табліца, пераклад))} — перакладзенае ў translation/ і ў іншых work/."""
    res: dict[str, Counter] = defaultdict(Counter)
    seen = set()
    if tables.has_source(loc):
        for table, rows in tables.load_all(loc).items():
            for r in rows:
                if r["bel"].strip():
                    src = tables.effective_text(loc, r)
                    res[src][(table, r["bel"])] += 1
                    seen.add((table, r["key"]))
    for path in glob.glob(os.path.join(loc.work, "*.csv")):
        other = os.path.basename(path)[:-4]
        if other == name or "." in other:          # w1-root-05.part1 — старыя кавалкі
            continue
        for r in tables.read_csv(path):
            if r.get("bel", "").strip() and (r.get("table"), r["key"]) not in seen:
                res[tables.effective_text(loc, r)][(r.get("table", ""), r["bel"])] += 1
    return res


def translations(found: Counter, src: str, tables_ok: set[str]) -> Counter:
    """Пераклады арыгінала. Адно слова — толькі з тых самых табліц: «Cow» у мянушках і «Cow»
    у паляванні — розныя рэчы; доўжэйшы арыгінал адназначны і з любой табліцы."""
    one = len(words(src)) <= 1
    out: Counter = Counter()
    for (table, bel), c in found.items():
        if not one or table in tables_ok:
            out[bel] += c
    return out


def wiki_hits(loc: Loc, idx: Index) -> list[tuple]:
    from . import wiki
    if not os.path.exists(wiki.FILE):
        return []
    data = wiki.load()
    src = loc.source_lang
    names: dict[str, set[str]] = defaultdict(set)
    for k in data["entries"]:
        s, _, title = k.partition(":")
        if s == src:
            names[k].add(re.sub(r"\s*\([^)]*\)$", "", title))   # «Bahram (god)» → Bahram
    for a, k in data["aliases"].items():
        s, _, alias = a.partition(":")
        if s == src and k in data["entries"]:
            names[k].add(alias)
    hits = []
    for k, ns in names.items():
        n = sum(idx.count(t) for t in ns if _is_term(t) and (len(words(t)) > 1 or len(t) >= 5))
        if n:
            hits.append((k, data["entries"][k], n))
    hits.sort(key=lambda h: (-h[2], h[0].casefold()))
    return hits


def _esc(s: str) -> str:
    s = s.replace("\n", "\\n").replace("|", "\\|")
    return s if len(s) <= CELL else s[:CELL - 1] + "…"


def build(loc: Loc, name: str, rows: list[dict]) -> tuple[str, dict]:
    texts = [tables.effective_text(loc, r) for r in rows]
    idx = Index(texts)
    todo = [r for r, t in zip(rows, texts) if t.strip() and not r.get("bel", "").strip()]
    gl = glossary_hits(loc, idx)
    tm = terms_hits(loc, name, idx)
    kn = known(loc, name)
    exact = []
    for r in todo:
        src = tables.effective_text(loc, r)
        v = translations(kn[src], src, {r.get("table", "")}) if src in kn else None
        if v:
            exact.append((r, v))
    batch_tables = {r.get("table", "") for r in rows}
    gl_terms = {tuple(words(en)) for en, *_ in gl}
    groups: dict[tuple, tuple[Counter, Counter]] = {}
    for src, found in kn.items():
        if "\n" in src or "\\n" in src or re.search(r"[$\[\]#@{}<>]", src) or not _is_term(src):
            continue
        ws = tuple(words(src))
        if ws in gl_terms or (len(ws) == 1 and not src.strip()[:1].isupper()):
            continue                     # адно слова з малой — звычайна кавалак сказа (weak → слаб)
        names, bels = groups.setdefault(ws, (Counter(), Counter()))
        names[src.strip(" .:!?,")] += 1
        for b, c in translations(found, src, batch_tables).items():
            if b.strip() != src.strip():
                bels[b.strip()] += c
    short = []
    for ws, (names, bels) in groups.items():
        n = idx.count(" ".join(ws))
        if n and bels:
            short.append((names.most_common(1)[0][0], bels, n))
    short.sort(key=lambda h: (-h[2], h[0].casefold()))
    wk = wiki_hits(loc, idx)

    out = [f"# Даведнік для пачкі `{name}` ({loc.name})", "",
           "Сабраны `belloc batch context`: толькі тое, што сустракаецца ў арыгінале пачкі. "
           "Гласарый абавязковы; рашэнні папярэдніх пачак і ўжо перакладзенае — трымацца іх, "
           "калі няма важкай прычыны (тады — у terms.md).", ""]

    out += [f"## Гласарый ({len(gl)})", "", "| арыгінал | bel | род | заўвага | секцыя | у пачцы |",
            "|---|---|---|---|---|---|"]
    for en, e, section, n in gl:
        alt = f" (таксама: {', '.join(e['alt'])})" if e.get("alt") else ""
        out.append(f"| {_esc(en)} | {_esc(e.get('bel', '') + alt)} | {e.get('gender', '')} "
                   f"| {_esc(e.get('note', ''))} | {section} | {n} |")

    out += ["", f"## Рашэнні папярэдніх пачак — work/*.terms.md ({len(tm)})", "",
            "Радок табліцы terms.md як ёсць (першы слупок — арыгінал, другі — bel) і пачка.", ""]
    for cells, other, n in tm:
        out.append(f"- `{other}` ×{n}: " + " | ".join(_esc(c) for c in cells if c))

    out += ["", f"## Ужо перакладзена — такі самы арыгінал ({len(exact)})", "",
            "Радкі пачкі, чый арыгінал ужо ёсць у перакладзеным. Узяць гэты пераклад (разметка — "
            "як у сваім арыгінале); розныя варыянты — выбраць адзін.", ""]
    for r, variants in exact:
        vs = " ‖ ".join(f"{_esc(b)}" + (f" (×{c})" if len(variants) > 1 else "")
                        for b, c in variants.most_common(3))
        out.append(f"- {r.get('table', '')} / `{r['key']}` → {vs}")

    shown = short[:SHORT_LIMIT]
    out += ["", f"## Кароткія назвы з перакладзенага ({len(shown)}"
            + (f" з {len(short)}" if len(short) > len(shown) else "") + ")", "",
            "Кароткія радкі (да 4 слоў), якія ўжо перакладзены і сустракаюцца ў тэксце пачкі. "
            "‖ — у перакладзеным ёсць розныя варыянты.", ""]
    for src, variants, n in shown:
        vs = " ‖ ".join(_esc(b) + (f" (×{c})" if len(variants) > 1 else "")
                        for b, c in variants.most_common(3))
        out.append(f"- {_esc(src)} → {vs}  ·×{n}")

    out += ["", f"## Вікіпедыя — dicts/wikipedia.json ({len(wk)})", ""]
    for k, e, n in wk:
        be = e.get("be") or (f"{e['be_label']} (метка Вікіданых)" if e.get("be_label") else "— (be-артыкула няма)")
        note = f" · заўвага: {e['note']}" if e.get("note") else ""
        out.append(f"- {k.partition(':')[2]} → {be}{note}")
    out.append("")
    stats = {"glossary": len(gl), "terms": len(tm), "exact": len(exact),
             "short": len(short), "wiki": len(wk), "todo": len(todo)}
    return "\n".join(out), stats


def run(loc: Loc, names: list[str]):
    from . import batch
    for name in names:
        rows = batch.read_work(loc, name)
        text, st = build(loc, name, rows)
        path = os.path.join(loc.build, f"context-{name}.md")
        os.makedirs(loc.build, exist_ok=True)
        with open(path, "w", encoding="utf-8", newline="\n") as f:
            f.write(text)
        print(f"{name}: гласарый {st['glossary']}, рашэнні {st['terms']}, гатовы пераклад "
              f"{st['exact']}/{st['todo']}, кароткія {st['short']}, Вікіпедыя {st['wiki']}, "
              f"{len(text.encode('utf-8')) // 1024} КБ → {path}")
