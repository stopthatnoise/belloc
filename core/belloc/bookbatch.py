"""Пачкі кнігі — каб некалькі агентаў перакладалі паралельна, як `belloc batch` у гульняў.

Пачка — кавалак адной часткі кнігі: блокі арыгінала ад `from` да `to` уключна.
Спіс — у books/<кніга>/batches.json:

  {
    "ch02-a": {"wave": 1, "unit": "ch02", "from": "p1", "to": "p80", "title": "пробная пачка"},
    "ch02-b": {"wave": 2, "unit": "ch02", "from": "p81"},
    "ch03":   {"wave": 2, "unit": "ch03"}
  }

  Без from — ад пачатку часткі, без to — да канца. Блок належыць ПЕРШАЙ пачцы
  (у парадку файла), якая яго ўзяла, — так «рэшта часткі» апісваецца апошняй
  пачкай без from. Ключы на «_» — каментары.

Працоўныя файлы — local/books/<кніга>/work/ (у іх арыгінал, таму толькі лакальныя):
<пачка>.src.md — арыгінал пачкі, <пачка>.md — пазнакі з translation/ з тым, што ўжо
перакладзена. Агент піша толькі <пачка>.md і <пачка>.terms.md; у translation/
пераносіць каардынатар:

    python -X utf8 -m belloc book batch plan   <кніга> [--words 5500]  # batches.json па раздзелах (калі яго няма)
    python -X utf8 -m belloc book batch status <кніга>                 # пакрыццё і прагрэс
    python -X utf8 -m belloc book batch export <кніга> --wave 1        # work/<пачка>.src.md і .md (не перазапісвае)
    python -X utf8 -m belloc book batch lint   <кніга> ch02-a          # праверка пары і лінтэр → build/lint-ch02-a.md
    python -X utf8 -m belloc book batch apply  <кніга> --wave 1        # пераклад → translation/<частка>.md

export ставіць у пазнакі work/ хэш цяперашняга арыгінала і запамінае, што запісаў
(work/<пачка>.export.json). apply пераносіць у translation/ толькі блокі пачкі, якія агент
змяніў; астатні тэкст файла застаецца байт у байт. Прапускаюцца (з паведамленнем) блокі,
чый арыгінал змяніўся пасля export, і блокі, якія пасля export змянілі ў translation/
(праўка каардынатара не перазапісваецца). Калі пасля пераносу хоць адна частка не
разбіраецца (напр. дзве пачкі далі зносцы адну метку), не запісваецца нічога. Усім
камандам патрэбны арыгінал — спачатку extract.
"""
from __future__ import annotations

import json
import os
import re

from belloc import book as books
from belloc import documents
from belloc.documents import translation

SPEC = "batches.json"
WORDS = 5500                     # слоў у пачцы па змаўчанні (plan): раздзел ці яго частка


def _say(msg: str = ""):
    print(msg)


def _read(path: str) -> str:
    with open(path, encoding="utf-8") as f:
        return f.read()


def _write(path: str, text: str):
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        f.write(text)


def _filled(block) -> bool:
    return bool(block.body or block.notes)


def _words(block) -> int:
    return len(" ".join([block.text, *(n.text for n in block.notes)]).split())


def work_path(book: books.Book, name: str, src: bool = False) -> str:
    return book.local_path("work", f"{name}.src.md" if src else f"{name}.md")


def _snapshot_path(book: books.Book, name: str) -> str:
    """Што export запісаў (і што было ў translation/): apply пераносіць толькі змененае агентам."""
    return book.local_path("work", f"{name}.export.json")


# ---------------------------------------------------------------- batches.json

def raw_spec(book: books.Book) -> dict:
    path = book.path(SPEC)
    if not os.path.exists(path):
        raise SystemExit(f"няма {path} — `belloc book batch plan {book.id}` або напісаць рукамі "
                         f"(фармат — docstring core/belloc/bookbatch.py)")
    try:
        data = json.loads(_read(path))
    except json.JSONDecodeError as e:
        raise SystemExit(f"{path}: зламаны JSON — радок {e.lineno}, слупок {e.colno}: {e.msg}") from None
    if not isinstance(data, dict):
        raise SystemExit(f"{path}: мусіць быць аб'ектам {{пачка: {{unit, from?, to?, wave?}}}}")
    return data


def spec(book: books.Book) -> dict:
    return {k: v for k, v in raw_spec(book).items() if not k.startswith("_")}


def _source(book: books.Book, uid: str) -> list:
    path = book.source(uid)
    if not os.path.isfile(path):
        raise SystemExit(f"няма {path} — спачатку `belloc book extract {book.id}`")
    return documents.load(path)


def _translation(book: books.Book, uid: str) -> list:
    path = book.translation(uid)
    if not os.path.isfile(path):
        raise SystemExit(f"няма {path} — `belloc book split {book.id}`")
    try:
        return documents.load(path)
    except documents.DocumentError as e:
        raise SystemExit(str(e)) from None


def _translation_or_none(book: books.Book, uid: str) -> list | None:
    """Пераклад часткі або None (няма файла ці не разбіраецца — з папярэджаннем):
    чужая зламаная частка не павінна спыняць працу з гэтай пачкай."""
    path = book.translation(uid)
    if not os.path.isfile(path):
        return None
    try:
        return documents.load(path)
    except documents.DocumentError as e:
        _say(f"  {uid}: пераклад не разбіраецца, частка прапушчана — {e} [папярэджанне]")
        return None


def assign(book: books.Book, sp: dict | None = None) -> dict[str, tuple[str, list[str]]]:
    """{пачка: (частка, [id блокаў па парадку])}; памылкі ў batches.json → SystemExit (усе разам)."""
    sp = spec(book) if sp is None else sp
    units = [u["id"] for u in book.units]
    ids_of: dict[str, list[str]] = {}
    claimed: set[tuple[str, str]] = set()
    out, errors = {}, []
    for name, b in sp.items():
        if not isinstance(b, dict) or b.get("unit") not in units:
            errors.append(f"{name}: «unit» — адна з частак book.json ({', '.join(units)})")
            continue
        wave = b.get("wave", 1)
        if not isinstance(wave, int) or isinstance(wave, bool) or wave < 1:
            errors.append(f"{name}: «wave» — цэлы лік ад 1")
        uid = b["unit"]
        if uid not in ids_of:
            ids_of[uid] = [x.id for x in _source(book, uid)]
        ids = ids_of[uid]
        lo, hi = 0, len(ids) - 1
        for key in ("from", "to"):
            if key in b and b[key] not in ids:
                errors.append(f"{name}: «{key}» {b[key]!r} — такога блока няма ў {uid}")
        if any(key in b and b[key] not in ids for key in ("from", "to")):
            continue
        lo = ids.index(b["from"]) if "from" in b else lo
        hi = ids.index(b["to"]) if "to" in b else hi
        if lo > hi:
            errors.append(f"{name}: «from» {b['from']} пасля «to» {b['to']}")
            continue
        mine = [i for i in ids[lo:hi + 1] if (uid, i) not in claimed]
        if not mine:
            errors.append(f"{name}: усе блокі ўжо ўзялі папярэднія пачкі — праверце from/to")
            continue
        claimed |= {(uid, i) for i in mine}
        out[name] = (uid, mine)
    if errors:
        raise SystemExit(f"{book.path(SPEC)}:\n  " + "\n  ".join(errors))
    return out


def names_of(book: books.Book, names: list[str], wave: int | None) -> list[str]:
    """Пачкі па імёнах і (або) усе пачкі хвалі; невядомае імя → SystemExit."""
    sp = spec(book)
    names = list(names)
    if wave is not None:
        names += [n for n, b in sp.items() if isinstance(b, dict) and b.get("wave", 1) == wave and n not in names]
    unknown = [n for n in names if n not in sp]
    if unknown:
        raise SystemExit(f"пачак няма ў {SPEC}: {', '.join(unknown)}")
    return names


# ---------------------------------------------------------------- plan, status

SCENE_BREAK = re.compile(r"^[\s*⁂•·∗~_—–-]*[*⁂•·∗~][\s*⁂•·∗~_—–-]*$")   # «* * *», «⁂», «~ ~ ~»
PARAGRAPH = 9                    # прыярытэт разрэзу ў звычайным абзацы — апошні сродак


def _cut_rank(block) -> int:
    """Наколькі добра пачаць пачку з гэтага блока (менш — лепш): 1–6 — загаловак гэтага
    ўзроўню, 7 — падзел сцэн («* * *» пачынае новую пачку), 9 — звычайны абзац (сярод сцэны)."""
    if block.level:
        return block.level
    if SCENE_BREAK.match(block.body.strip()) and len(block.body.strip()) <= 12:
        return 7
    return PARAGRAPH


def _even(blocks: list, words: int) -> list[list]:
    """Апошні сродак: роўныя кавалкі па словах (раздзел без унутраных межаў)."""
    total = sum(_words(b) for b in blocks)
    n = max(1, round(total / words))
    size = total / n
    groups, cur, acc = [], [], 0
    for b in blocks:
        cur.append(b)
        acc += _words(b)
        if acc >= size * (len(groups) + 1) and len(groups) < n - 1:
            groups.append(cur)
            cur = []
    if cur:
        groups.append(cur)
    return groups


def groups(blocks: list, words: int = WORDS) -> list[tuple[list, bool]]:
    """Падзел часткі на пачкі па структуры: [(блокі, ці разрэзаная сцэна)].

    Пачка — раздзел (ад загалоўка да наступнага), некалькі суседніх малых раздзелаў разам
    (пакуль разам не больш за `words`) або, калі раздзел большы за 1,5 × `words`, яго кавалкі
    па ўнутраных межах: падзагалоўках, потым падзелах сцэн («* * *»). Толькі раздзел без
    такіх межаў рэжацца па словах сярод абзацаў — такія пачкі пазначаюцца (True).
    """
    limit = words * 3 // 2

    def split(seq: list, rank_from: int) -> list[tuple[list, bool]]:
        if sum(_words(b) for b in seq) <= limit:
            return [(seq, False)]
        ranks = sorted({_cut_rank(b) for b in seq[1:]} - {PARAGRAPH})
        ranks = [r for r in ranks if r >= rank_from]
        if not ranks:
            return [(g, True) for g in _even(seq, words)]
        rank = ranks[0]
        segs, cur = [], []
        for b in seq:
            if cur and _cut_rank(b) <= rank:
                segs.append(cur)
                cur = []
            cur.append(b)
        segs.append(cur)
        out: list[tuple[list, bool]] = []
        pack, acc = [], 0
        for seg in segs:
            n = sum(_words(b) for b in seg)
            small = acc < words // 4                       # назва часткі, кароткі ўступ — не асобнай пачкай
            if n > limit and not (pack and small):         # вялікі кавалак — асобна, глыбей
                if pack:
                    out.append((pack, False))
                    pack, acc = [], 0
                out += split(seg, rank + 1)
                continue
            if n > limit:                                  # кароткае перад вялікім — у яго першы кавалак,
                first, *rest = split(seg, rank + 1)        # калі не выйдзе за мяжу
                if acc + sum(_words(b) for b in first[0]) <= limit:
                    out.append((pack + first[0], first[1]))
                else:
                    out.append((pack, False))
                    out.append(first)
                out += rest
                pack, acc = [], 0
                continue
            if pack and acc + n > words and not (small and acc + n <= limit):
                out.append((pack, False))
                pack, acc = [], 0
            pack = pack + seg
            acc += n
        if pack:
            tail = sum(_words(b) for b in pack)
            if out and not out[-1][1] and tail < words // 4 and \
                    sum(_words(b) for b in out[-1][0]) + tail <= limit:
                out[-1] = (out[-1][0] + pack, False)       # кароткі канец — да папярэдняй
            else:
                out.append((pack, False))
        return out

    return split(list(blocks), 1) if blocks else []


def plan(book: books.Book, words: int = WORDS, force: bool = False) -> int:
    """batches.json па структуры кнігі (`groups`): пачка — раздзел або некалькі малых,
    вялікі раздзел — па падзагалоўках і падзелах сцэн; каля `words` слоў.

    Усе пачкі — хваля 2. Пробную пачку (хваля 1) выбірае каардынатар: прадстаўнічую,
    з дыялогам, імёнамі і месцамі; першая пачка кнігі (прадмова, тытул) звычайна не такая.
    """
    path = book.path(SPEC)
    if os.path.exists(path) and not force:
        raise SystemExit(f"{path} ужо ёсць — не перазапісваю (--force)")
    if words < 1:
        raise SystemExit("--words — колькі слоў у пачцы, ад 1")
    data: dict = {"_about": "пачкі кнігі: docs/new-book.md, фармат — core/belloc/bookbatch.py; "
                            "пробнай пачцы (прадстаўнічай: дыялог, імёны, месцы) пастаўце wave 1"}
    cut = 0
    for u in book.units:
        uid = u["id"]
        gs = groups(_source(book, uid), words)
        for k, (g, mid) in enumerate(gs):
            name = uid if len(gs) == 1 else (f"{uid}-{chr(ord('a') + k)}" if len(gs) <= 26
                                             else f"{uid}-{k + 1:02}")
            entry = {"wave": 2, "unit": uid}
            if len(gs) > 1:
                entry["from"], entry["to"] = g[0].id, g[-1].id
            data[name] = entry
            cut += mid
            _say(f"  {name:12} хваля {entry['wave']}  {g[0].id:>6}–{g[-1].id:<6} блокаў {len(g):4}  "
                 f"слоў {sum(_words(b) for b in g):6}" + ("  ← разрэз сярод абзацаў" if mid else ""))
    _write(path, json.dumps(data, ensure_ascii=False, indent=2) + "\n")
    _say(f"→ {path}: {len(data) - 1} пачак, усе ў хвалі 2. Выберыце пробную пачку (дыялог, імёны, "
         f"месцы) і пастаўце ёй \"wave\": 1.")
    if cut:
        _say(f"  {cut} пачак пачынаюцца або сканчаюцца сярод абзацаў (у раздзеле няма падзагалоўкаў і "
             f"«* * *»): праверце, ці не пасярэдзіне сцэны, і пасуньце from/to рукамі.")
    return 0


def status(book: books.Book) -> int:
    sp = spec(book)
    batches = assign(book, sp)
    src = {u["id"]: {b.id: b for b in _source(book, u["id"])} for u in book.units}
    tr = {u["id"]: {b.id: b for b in _translation_or_none(book, u["id"]) or []} for u in book.units}
    _say(f"  {'пачка':12} {'хваля':>5} {'частка':8} {'блокаў':>6} {'слоў':>6} {'зроблена':>9}  work/")
    for name, (uid, ids) in batches.items():
        need = [i for i in ids if _filled(src[uid][i])]
        done = [i for i in need if i in tr[uid] and _filled(tr[uid][i])]
        left = sum(_words(src[uid][i]) for i in need if i not in done)
        work = ""
        if os.path.isfile(work_path(book, name)):
            try:
                wb = {b.id: b for b in documents.load(work_path(book, name))}
                work = f"{sum(1 for i in need if i in wb and _filled(wb[i]))}/{len(need)}"
            except documents.DocumentError:
                work = "не разбіраецца"
        wave = sp[name].get("wave", 1)
        _say(f"  {name:12} {wave:>5} {uid:8} {len(need):6} {left:6} {len(done):4}/{len(need):<4}  {work}")
    claimed = {(uid, i) for uid, ids in batches.values() for i in ids}
    free = [f"{uid}/{i}" for uid, blocks in src.items() for i, b in blocks.items()
            if _filled(b) and (uid, i) not in claimed and not (i in tr[uid] and _filled(tr[uid][i]))]
    shown = f" — {', '.join(free[:5])}" + ("…" if len(free) > 5 else "") if free else ""
    _say(f"  блокаў без пачкі (неперакладзеных): {len(free)}{shown}")
    if not any(b.get("wave", 1) == 1 for b in sp.values()):
        _say("  пробнай пачкі няма: пастаўце адной прадстаўнічай пачцы \"wave\": 1 (docs/new-book.md, крок 4)")
    return 0


# ---------------------------------------------------------------- export, apply, lint

def _chunks(text: str) -> tuple[str, dict[str, tuple[int, int]]]:
    text, sp = documents.spans(text)
    return text, {i: (s, e) for i, s, e in sp}


def export(book: books.Book, names: list[str], force: bool = False) -> int:
    batches = assign(book)
    for name in names:
        uid, ids = batches[name]
        out_src, out_tr = work_path(book, name, src=True), work_path(book, name)
        if os.path.exists(out_tr) and not force:
            _say(f"{name}: {out_tr} ужо ёсць — не перазапісваю (--force)")
            continue
        src_blocks = {b.id: b for b in _source(book, uid)}
        tr_blocks = {b.id: b for b in _translation(book, uid)}
        missing = [i for i in ids if i not in tr_blocks]
        if missing:
            raise SystemExit(f"{name}: у {book.translation(uid)} няма блокаў {', '.join(missing[:5])} — "
                             f"`belloc book check {book.id}`")
        src_text, src_at = _chunks(_read(book.source(uid)))
        tr_text, tr_at = _chunks(_read(book.translation(uid)))
        src_out, tr_out, snap = [], [], {}
        for i in ids:
            s, e = src_at[i]
            src_out.append(src_text[s:e].strip("\n"))
            s, e = tr_at[i]
            old = tr_text[s:e].strip("\n")
            # у пазнацы — хэш арыгінала, які агент бачыць у .src.md (не стары з translation/):
            # так apply адрозніць пераклад з гэтага арыгінала ад перакладу з папярэдняга
            anchor = tr_blocks[i].anchor
            head = f"{i} #{translation.short_hash(src_blocks[i])}" + (f": {anchor}" if anchor else "")
            chunk = f"<!-- {head} -->" + old.partition("-->")[2]
            tr_out.append(chunk)
            snap[i] = {"translation": old, "work": chunk}
        _write(out_src, "\n\n".join(src_out) + "\n")
        _write(out_tr, "\n\n".join(tr_out) + "\n")
        _write(_snapshot_path(book, name),
               json.dumps({"unit": uid, "blocks": snap}, ensure_ascii=False, indent=1) + "\n")
        todo = [i for i in ids if _filled(src_blocks[i]) and not _filled(tr_blocks[i])]
        _say(f"{name}: {len(ids)} блокаў ({len(todo)} перакладаць, "
             f"{sum(_words(src_blocks[i]) for i in todo)} слоў) → {out_tr}")
    return 0


def apply(book: books.Book, names: list[str], dry_run: bool = False) -> int:
    batches = assign(book)
    by_unit: dict[str, list[str]] = {}
    for name in names:
        by_unit.setdefault(batches[name][0], []).append(name)
    results, broken = {}, []
    for uid, unit_names in by_unit.items():
        src = {b.id: b for b in _source(book, uid)}
        _translation(book, uid)
        text, at = _chunks(_read(book.translation(uid)))
        new = {i: text[s:e] for i, (s, e) in at.items()}
        changed_unit = 0
        for name in unit_names:
            path, snap_path = work_path(book, name), _snapshot_path(book, name)
            if not os.path.isfile(path):
                raise SystemExit(f"няма {path} — спачатку `belloc book batch export {book.id} {name}`")
            if not os.path.isfile(snap_path):
                raise SystemExit(f"няма {snap_path} (што запісаў export) — без яго apply не адрозніць "
                                 f"праўкі агента: `belloc book batch export {book.id} {name} --force`")
            snap = json.loads(_read(snap_path))["blocks"]
            try:
                wtext, wat = _chunks(_read(path))
                wblocks = documents.parse(wtext)
            except documents.DocumentError as e:
                raise SystemExit(f"{path}: {e}") from None
            mine = set(batches[name][1])
            changed = skipped = 0
            for b in wblocks:
                if not _filled(b):
                    continue
                s, e = wat[b.id]
                core = wtext[s:e].strip("\n")
                current = new[b.id].strip("\n") if b.id in new else None
                exported = snap.get(b.id, {})
                if core == exported.get("work") or core == current:
                    continue                    # агент блок не мяняў або ён ужо перанесены
                why = ("не з гэтай пачкі" if b.id not in mine or b.id not in snap else
                       "няма ў translation" if current is None else
                       "арыгінал змяніўся пасля export"
                       if b.orig_hash != translation.short_hash(src[b.id]) else
                       "у translation/ блок змянілі пасля export — правер і перанясі рукамі"
                       if current != exported["translation"] else "")
                if why:
                    _say(f"  {name}: {b.id} — {why}, прапушчана")
                    skipped += 1
                    continue
                old = new[b.id]
                new[b.id] = core + (old[len(old.rstrip("\n")):] or "\n")
                changed += 1
            changed_unit += changed
            _say(f"{name}: перанесена {changed}, прапушчана {skipped}")
        if not changed_unit:
            continue
        first = min(s for s, _ in at.values())
        result = text[:first] + "".join(new[i] for i in sorted(at, key=lambda i: at[i][0]))
        try:
            documents.parse(result)
        except documents.DocumentError as e:
            broken.append(f"{uid}: {e}")
        results[uid] = result
    if broken:
        # усё або нічога: інакш адна частка ўжо перанесена, а другая — не
        _say("пасля пераносу пераклад не разбіраецца — нічога не запісана ні ў адну частку:\n  "
             + "\n  ".join(broken))
        return 1
    if dry_run:
        _say("(--dry-run: нічога не запісана)")
        return 0
    for uid, result in results.items():
        _write(book.translation(uid), result)
    return 0


def _book_note_kinds(book: books.Book) -> set[str]:
    """Віды зносак ва ўсёй кнізе; часткі без перакладу або са зламаным — без іх."""
    kinds: set[str] = set()
    for u in book.units:
        tr = _translation_or_none(book, u["id"])
        if tr is not None:
            kinds |= translation.note_kinds(_source(book, u["id"]), tr, book.note_kinds(u["id"]), book.note_marks)
    return kinds


def lint(book: books.Book, names: list[str], extra: list[str]) -> int:
    """Праверка пары пачкі (як `book check`) і лінтэр па ёй → build/lint-<пачка>.md."""
    from belloc.cli import run_lint
    batches = assign(book)
    kinds = _book_note_kinds(book)
    code = 0
    for name in names:
        uid = batches[name][0]
        paths = work_path(book, name, src=True), work_path(book, name)
        for p in paths:
            if not os.path.isfile(p):
                raise SystemExit(f"няма {p} — спачатку `belloc book batch export {book.id} {name}`")
        try:
            src, tr = documents.load(paths[0]), documents.load(paths[1])
        except documents.DocumentError as e:
            _say(f"{name}: {e} [памылка]")
            code = 1
            continue
        found = translation.check(src, tr, book.note_kinds(uid), book.note_marks, kinds)
        for f in found:
            _say(f"{name}/{f} [{'памылка' if f.level == 'error' else 'папярэджанне'}]")
        code |= int(any(f.level == "error" for f in found))
        paired, mono = translation.pairs(src, tr, uid)
        files = {}
        for kind, data in (("pairs", paired), ("mono", mono)):
            files[kind] = os.path.join(book.build, f"batch-{name}-{kind}.json")
            _write(files[kind], json.dumps({"strings": data}, ensure_ascii=False, indent=1))
        code |= run_lint(book, files["pairs"], os.path.join(book.build, f"lint-{name}.md"), extra,
                         mono=files["mono"] if mono else None) or 0
    return code
