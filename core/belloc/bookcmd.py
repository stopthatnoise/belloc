"""Каманды кніг: `python -X utf8 -m belloc book <дзеянне> <кніга>`.

    new      books/<id>/book.json-нарыхтоўка; --original ФАЙЛ|https://… — арыгінал у local/
             (файл па https:// спампоўваецца, адрас і SHA-256 — у book.json)
    extract  арыгінал → local/books/<id>/source/_all.md (уся плынь блокаў) і выявы,
             потым split; для PDF — колькі старонак з тэкставым пластом, з OCR, пустых;
             калі файла арыгінала няма, а ў book.json ёсць original_url, — спампоўвае яго
    split    _all.md → source/<частка>.md па units з book.json (без новага чытання
             арыгінала) + нарыхтоўкі translation/<частка>.md, калі іх яшчэ няма
    batch    пачкі і хвалі для паралельнага перакладу, як `belloc batch` у гульняў:
             batch plan|status|export|lint|apply <кніга> [пачкі…] [--wave N] (bookbatch.py)
    edit     рэдактура часткі цалкам: edit export|apply <кніга> <частка…> (bookedit.py) — рэдактар
             правіць толькі беларускі тэкст; apply не пераносіць праўку, што выкідае ці
             апусташае блок, мяняе пазнакі, від блока або зноскі; змененыя блокі → work/edit-<частка>.changes.md
    check    book.json і кожная пара «арыгінал — пераклад» (documents.translation);
             вокладка і шрыфты, пакуль не выбраныя (design);
             --stamp — паставіць хэш арыгінала перакладзеным блокам; гласарый — тыя ж
             праверкі, што `belloc glossary` (памылкі — glossary.validate, папярэджанні —
             месцы без праверкі, glossary.unverified)
    glossary гласарый кнігі → build/glossary.md (glossary.run, як `belloc glossary`); --check
    facts    рэестр фактаў local/books/<id>/facts.json (facts.py): адзінка — «<частка>/<блок>»
             (ch02/p69), кантэкст — блок арыгінала і перакладу; --pending — толькі
             непацверджаныя і састарэлыя
    style    сігналы стылю (bookstyle.py): даўжыня сказаў, двукроп'і, дужкі, працяжнікі на 1000
             слоў — пераклад побач з арыгіналам, па частках і пачках; самыя доўгія сказы → build/style.md;
             --top N
    lint     пары для лінтэра → build/pairs.json, build/mono.json → build/lint_report.md
    build    MD, EPUB, PDF у local/books/<id>/build/: шрыфты з «fonts» (Google Fonts,
             з праверкай пакрыцця; у EPUB — падмноства шрыфтоў для іўрыту і іншых
             пісьменстваў тэксту, fonts.embed), вокладка з «cover» (без яе — classic);
             папярэджвае, калі вокладка — чарнавік або няма «fonts» (design);
             --only md,epub,pdf,cover (cover — толькі PNG вокладкі); --draft — і з памылкамі праверкі, без папярэджанняў
             пра вокладку; --epubcheck

<кніга> — імя папкі ў books/ (tshemerinsky-motele) або шлях да яе. Падрабязна —
docs/new-book.md.
"""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess

from belloc import book as books
from belloc import config, documents
from belloc.documents import translation
from belloc.install.paths import inside

ALL = "_all"                     # уся вынятая плынь: id часткі не можа пачынацца з «_»
FORMATS = ("md", "epub", "pdf")
EXTRA = ("cover",)               # толькі па --only: PNG вокладкі для варыянтаў (docs/new-book.md, крок 7)
TYPST_DEFAULT = "Libertinus Serif"     # шрыфт тэксту Typst па змаўчанні

TEMPLATE = {
    "title": "",
    "original_title": "",
    "english_title": "",
    "original_language": "",
    "author": {"name": "", "be": "", "file_as": ""},
    "contributors": [{"name": "", "role": "translator"}],
    "source": {"edition": "", "url": ""},
    "original": "",
    "units": [{"id": "text"}],
}


def _say(msg: str = ""):
    print(msg)


def _source_path(book: books.Book) -> str:
    return book.source(ALL)


# ---------------------------------------------------------------- new

def new(bid: str, original: str | None = None, root: str | None = None) -> books.Book:
    """Новая кніга: books/<id>/book.json і translation/, арыгінал — у local/books/<id>/original/."""
    problem = books.check_id(bid)
    if problem:
        raise SystemExit(problem)
    d = os.path.join(root or config.BOOK.repo, bid)
    if os.path.exists(d):
        raise SystemExit(f"кніга «{bid}» ужо ёсць: {d}")
    raw = json.loads(json.dumps(TEMPLATE))
    local = config.BOOK.local(bid)
    if original:
        if original.startswith("https://"):
            from belloc.documents import readers
            try:
                dl = readers.fetch(original)
            except (OSError, ValueError) as e:
                raise SystemExit(f"не атрымалася спампаваць {original}: {e}") from None
            if dl.ext == ".html":
                raw["original"] = original          # старонка: чытаецца па адрасе (галоўны тэкст)
            else:
                _save_original(local, dl.name, dl.data)
                raw["original"] = dl.name
                raw["original_url"] = original
                raw["original_sha256"] = hashlib.sha256(dl.data).hexdigest()
        elif "://" in original:
            raise SystemExit("арыгінал па адрасе — толькі https://")
        elif not os.path.isfile(original):
            raise SystemExit(f"няма файла {original}")
        else:
            name = os.path.basename(original)
            os.makedirs(os.path.join(local, "original"), exist_ok=True)
            shutil.copyfile(original, os.path.join(local, "original", name))
            raw["original"] = name
    os.makedirs(os.path.join(d, "translation"))
    with open(os.path.join(d, config.BOOK.config), "w", encoding="utf-8", newline="\n") as f:
        json.dump(raw, f, ensure_ascii=False, indent=2)
        f.write("\n")
    _say(f"кніга: {d}\nлакальнае: {local}")
    _say("далей: запоўніць book.json (поля апісаныя ў core/belloc/book.py), потым `belloc book extract`")
    return books.load(d)


def _save_original(local: str, name: str, data: bytes) -> str:
    return _write(inside(os.path.join(local, "original"), name), data)


def _write(path: str, data: bytes) -> str:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as f:
        f.write(data)
    return path


def fetch_original(book: books.Book, get=None) -> str:
    """Файл арыгінала з original_url у local/books/<id>/original/; правяраецца original_sha256."""
    from belloc.documents import readers
    url, want = book.raw.get("original_url"), book.raw.get("original_sha256")
    path = book.original
    try:
        dl = readers.fetch(url, get=get)
    except (OSError, ValueError) as e:
        raise SystemExit(f"не атрымалася спампаваць арыгінал {url}: {e}") from None
    got = hashlib.sha256(dl.data).hexdigest()
    if want and got != want:
        raise SystemExit(f"арыгінал з {url} не той: SHA-256 {got}, у book.json {want}")
    if os.path.splitext(path)[1].lower() != dl.ext:
        raise SystemExit(f"па {url} — файл {dl.ext}, а «original» — {os.path.basename(path)}")
    _write(path, dl.data)                 # book.original — ужо праз inside()
    _say(f"арыгінал: {url} → {path}")
    return path


def _check_sha(book: books.Book, path: str):
    want = book.raw.get("original_sha256")
    if not want:
        return
    with open(path, "rb") as f:
        got = hashlib.file_digest(f, "sha256").hexdigest()
    if got != want:
        _say(f"увага: SHA-256 арыгінала {got}, у book.json {want} — пераклад рабіўся з іншага файла")


# ---------------------------------------------------------------- extract / split

def extract(book: books.Book) -> int:
    """Арыгінал → source/_all.md і source/images/, потым split."""
    from belloc.documents import readers
    if not book.raw.get("original"):
        raise SystemExit("у book.json няма «original»")
    try:
        path = book.original
    except ValueError as e:
        raise SystemExit(str(e)) from None
    if not path.startswith("https://") and not os.path.isfile(path):
        if not book.raw.get("original_url"):
            raise SystemExit(f"няма файла арыгінала {path} — пакладзіце яго ў {book.local_path('original')}"
                             " або дадайце «original_url» у book.json")
        fetch_original(book)
    elif not path.startswith("https://"):
        _check_sha(book, path)
    opts = {"ocr": book.raw["ocr"]} if book.raw.get("ocr") else {}
    src = readers.read(path, **opts)
    documents.save(_source_path(book), src.blocks)
    for name, data in src.images.items():           # ключ — імя ў images/ (у тэксце «images/<імя>»)
        name = name.removeprefix("images/")
        dst = book.local_path("source", "images", *name.split("/"))
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        with open(dst, "wb") as f:
            f.write(data)
    _say(f"блокаў: {len(src.blocks)} → {_source_path(book)}")
    if src.images:
        _say(f"выяў: {len(src.images)} → {book.local_path('source', 'images')} "
             f"(у books/<id>/images/ — толькі тыя, што можна публікаваць)")
    if src.pages:
        by = {}
        for n, how in sorted(src.pages.items()):
            by.setdefault(how, []).append(n)
        _say("старонкі: " + ", ".join(f"{how} {len(ns)}" for how, ns in sorted(by.items())))
        if by.get("empty"):
            _say(f"  без тэксту: {_ranges(by['empty'])} — OCR: \"ocr\" у book.json (код мовы Tesseract)")
        _say("  тэкставы пласт — чарнавік: звярыце з выявамі старонак")
    return split(book)


def _ranges(nums: list[int]) -> str:
    out, start = [], None
    for i, n in enumerate(nums):
        if start is None:
            start = n
        if i + 1 == len(nums) or nums[i + 1] != n + 1:
            out.append(f"{start}" if start == n else f"{start}–{n}")
            start = None
    return ", ".join(out)


def _align(book: books.Book, uid: str, unit_blocks: list, tr_blocks: list) -> str:
    """Арыгінал часткі, у якой ужо ёсць пераклад, — па блоках перакладу (bookalign)."""
    from belloc import bookalign
    if not any(b.orig_hash for b in tr_blocks):
        documents.save(book.source(uid), unit_blocks)
        return ""
    aligned, rep = bookalign.align(unit_blocks, tr_blocks)
    documents.save(book.source(uid), aligned)
    out = f" → {len(aligned)} па перакладзе, супалі {rep.matched}"
    if rep.unmatched:
        shown = ", ".join(rep.unmatched[:10]) + (" …" if len(rep.unmatched) > 10 else "")
        out += f"; не супалі {len(rep.unmatched)}: {shown} (`book check` пакажа, звярыце з выявай старонкі)"
    return out


def split(book: books.Book) -> int:
    """source/_all.md → source/<частка>.md + нарыхтоўкі перакладу, якіх яшчэ няма."""
    path = _source_path(book)
    if not os.path.isfile(path):
        raise SystemExit(f"няма {path} — спачатку `belloc book extract {book.id}`")
    unit_errors = [e for e in books.validate(book.raw) if "units" in e]
    if unit_errors:
        raise SystemExit("book.json:\n  " + "\n  ".join(unit_errors))
    blocks = documents.load(path)
    try:
        parts = books.split(blocks, book.units)
    except ValueError as e:
        raise SystemExit(str(e)) from None
    used = sum(len(b) for b in parts.values())
    for uid, unit_blocks in parts.items():
        tr = book.translation(uid)
        made = ""
        if not os.path.exists(tr):
            documents.save(book.source(uid), unit_blocks)
            documents.save(tr, translation.skeleton(unit_blocks), anchors=False)
            made = ", нарыхтоўка перакладу"
        else:
            made = _align(book, uid, unit_blocks, documents.load(tr))
        _say(f"  {uid}: {len(unit_blocks)} блокаў{made}")
        if not unit_blocks:
            _say(f"  {uid}: пустая частка — праверце pages/start у book.json")
    if used < len(blocks):
        _say(f"па-за часткамі: {len(blocks) - used} блокаў (тытул, выхадныя даныя?)")
    return 0


# ---------------------------------------------------------------- check / lint

def _pair(book: books.Book, uid: str) -> tuple[list, list]:
    src, tr = book.source(uid), book.translation(uid)
    if not os.path.isfile(src):
        raise SystemExit(f"няма {src} — `belloc book extract {book.id}` (арыгінал у local/ кожнага свой)")
    if not os.path.isfile(tr):
        raise SystemExit(f"няма {tr} — `belloc book split {book.id}`")
    return documents.load(src), documents.load(tr)


def check(book: books.Book, stamp: bool = False, quiet: bool = False) -> int:
    """Код 1, калі ёсць памылкі (папярэджанні не лічацца)."""
    errors = list(books.validate(book.raw))
    problem = books.check_id(book.id)
    if problem:
        errors.append(problem)
    for e in errors:
        _say(f"book.json: {e}")
    if any(e.startswith(("«units»", "«notes")) for e in errors):
        _say("часткі і зноскі ў book.json трэба выправіць да праверкі перакладу")
        return 1
    try:
        pairs = {u["id"]: _pair(book, u["id"]) for u in book.units}
    except documents.DocumentError as e:
        _say(f"памылка разбору: {e}")
        return 1
    kinds_all = set()
    for uid, (src, tr) in pairs.items():
        kinds_all |= translation.note_kinds(src, tr, book.note_kinds(uid), book.note_marks)
    n_err = len(errors)
    done = total = 0
    for uid, (src, tr) in pairs.items():
        if stamp and translation.stamp(src, tr):
            documents.save(book.translation(uid), tr, anchors=False)
        found = translation.check(src, tr, book.note_kinds(uid), book.note_marks, kinds_all)
        n_err += sum(f.level == "error" for f in found)
        total += sum(1 for b in src if b.body)
        done += sum(1 for b in tr if b.body)
        if not quiet:
            for f in found:
                _say(f"{uid}/{f} [{'памылка' if f.level == 'error' else 'папярэджанне'}]")
    n_err += _glossary(book, quiet)
    if not quiet:
        for w in design(book):
            _say(f"{w} [папярэджанне]")
    _say(f"перакладзена блокаў: {done} з {total}; памылак: {n_err}")
    return 1 if n_err else 0


def _has_images(path: str) -> bool:
    return os.path.isdir(path) and any(not n.startswith(".") for _, _, ns in os.walk(path) for n in ns)


def design(book: books.Book) -> list[str]:
    """Вокладка і шрыфты, якія яшчэ ніхто не выбраў (docs/new-book.md, «Вокладка і шрыфты»).

    Папярэджанні, не памылкі: чарнавік вокладкі; кніга з выявамі, а на вокладцы
    іх няма; няма «fonts» або «fonts.title» — тады ўсё набіраецца шрыфтам Typst.
    """
    from belloc.documents.writers import cover as covers
    spec = book.raw.get("cover")
    out = []
    if covers.is_draft(spec):
        out.append("вокладка: чарнавік — выбраць з варыянтаў, калі кніга перакладзена, "
                   "і паставіць «cover.status»: «final»")
    spec = spec if isinstance(spec, dict) else {}
    if not spec.get("image") and not spec.get("emblem") and spec.get("ornament") is None:
        where = [p for p, path in (("images/", book.path("images")),
                                   ("арыгінал", book.local_path("source", "images"))) if _has_images(path)]
        if where:
            out.append(f"вокладка: без выявы, а выявы ў кнізе ёсць ({', '.join(where)}) — "
                       f"паглядзець франтыспіс, ілюстрацыі, экслібрысы («cover.image» або «cover.emblem»)")
    fonts_spec = book.raw.get("fonts")
    if not fonts_spec:
        out.append(f"шрыфты: няма «fonts» — усё будзе набрана {TYPST_DEFAULT}, "
                   f"шрыфты прэсэта вокладкі не загрузяцца")
    elif isinstance(fonts_spec, dict) and not fonts_spec.get("title"):
        out.append("шрыфты: няма «fonts.title» — назва на вокладцы і загалоўкі набраныя шрыфтам тэксту")
    return out


def _glossary(book: books.Book, quiet: bool = False) -> int:
    """Гласарый кнігі — тыя ж праверкі, што `belloc glossary` у гульняў: памылкі
    (glossary.validate) і папярэджанні — месцы без "status": "verified" і "sources".
    Вяртае колькасць памылак."""
    from belloc import glossary
    data = glossary.load_layers(book.glossaries)
    errors = glossary.validate(data)
    for e in errors:
        _say(f"glossary: {e} [памылка]")
    todo = glossary.unverified(data)
    if todo and not quiet:
        for en, bel in todo:
            _say(f"glossary: месца без праверкі — {en} → {bel or '—'} [папярэджанне]")
    if todo:
        _say(f"месцаў без праверкі: {len(todo)} (крыніца і status verified у гласарыі, гл. docs/new-book.md)")
    drafts = _drafts_in_text(book, data)
    if drafts and not quiet:
        for en, bel, where in drafts:
            _say(f"glossary: назва-чарнавік у тэксце — {en} → {bel} ({', '.join(where[:5])}"
                 f"{' …' if len(where) > 5 else ''}) [папярэджанне]")
    if drafts:
        _say(f"назваў-чарнавікоў у тэксце: {len(drafts)} — праверыць да зборкі або пазначыць сумненне "
             f"ў зносцы перакладчыка (docs/new-book.md, крок 3)")
    pv = glossary.pravapis_todo(data)
    if pv:
        _say(f"правапіс — назваў праверыць: {len(pv)} (спіс з пунктамі Правілаў — "
             f"`belloc book glossary`, гл. docs/new-book.md)")
    return len(errors)


def _drafts_in_text(book: books.Book, data: dict) -> list[tuple[str, str, list[str]]]:
    """Запісы гласарыя з "status": "draft" (і месцы без "verified"), чыя беларуская назва (або
    форма з "forms") ёсць у перакладзе: [(арыгінал, bel, [«частка/блок»…])]. Чытач бачыць такую назву як факт, хоць
    яе ніхто не праверыў (Моталь, 2026-12: «Сайнік» замест Сернікаў)."""
    import re
    names = []
    for key, section in data.items():
        if not isinstance(section, dict):
            continue
        for en, info in section.items():
            if not isinstance(info, dict):
                continue
            status = info.get("status")
            # чарнавік — "draft" у любой секцыі; месца — і без "status" (як glossary.unverified);
            # імёны і тэрміны без "status" — звычайныя запісы, не сумненні
            if not (status == "draft" or key == "places" and status != "verified"):
                continue
            bel = info.get("bel")
            if not isinstance(bel, str) or bel.startswith("гл."):
                continue
            forms = info.get("forms") if isinstance(info.get("forms"), list) else []
            pats = []
            for name in [bel, *forms]:
                name = name.strip("«»\"„“ ") if isinstance(name, str) else ""
                if len(name) < 3:
                    continue
                if len(name) <= 4:                                  # кароткае — словам цалкам
                    pats.append(re.escape(name) + r"(?!\w)")
                else:                                               # склонавыя канчаткі
                    pats.append(re.escape(name[:max(4, len(name) - 2)]))
            if pats:
                names.append((en, bel, re.compile(r"(?<!\w)(?:" + "|".join(pats) + r")", re.I)))
    if not names:
        return []
    found: dict[str, list[str]] = {}
    for u in book.units:
        try:
            blocks = documents.load(book.translation(u["id"]))
        except (OSError, documents.DocumentError):
            continue
        for b in blocks:
            text = "\n".join([b.body, *(n.text for n in b.notes if n.kind != "translator")])
            for en, _, rx in names:
                if rx.search(text):
                    found.setdefault(en, []).append(f"{u['id']}/{b.id}")
    return [(en, bel, found[en]) for en, bel, _ in names if en in found]


def _block_text(block) -> str:
    return "\n".join([block.body, *(n.text for n in block.notes)]).strip()


def facts_units(book: books.Book) -> dict[str, tuple[str | None, str]]:
    """Блокі кнігі як адзінкі рэестра фактаў: «<частка>/<блок>» → (арыгінал, пераклад).

    Арыгінал — з local/books/<id>/source/; без extract яго няма — None, і
    source_quote не правяраецца (як у гульняў).
    """
    import sys
    out = {}
    missing = False
    for u in book.units:
        uid = u["id"]
        tr = book.translation(uid)
        if not os.path.isfile(tr):
            continue
        src_path = book.source(uid)
        src = {b.id: _block_text(b) for b in documents.load(src_path)} if os.path.isfile(src_path) else None
        missing |= src is None
        for b in documents.load(tr):
            out[f"{uid}/{b.id}"] = (src.get(b.id) if src is not None else None, _block_text(b))
    if missing:
        print("арыгінала няма (спачатку extract) — source_quote не правяраецца", file=sys.stderr)
    return out


def lint(book: books.Book, extra: list[str]) -> int:
    from belloc.cli import run_lint
    paired, mono = {}, {}
    for u in book.units:
        src, tr = _pair(book, u["id"])
        p, m = translation.pairs(src, tr, u["id"])
        for k, v in p.items():
            translation._put(paired, k, v)
        mono.update(m)
    os.makedirs(book.build, exist_ok=True)
    files = {}
    for name, data in (("pairs", paired), ("mono", mono)):
        files[name] = os.path.join(book.build, f"{name}.json")
        with open(files[name], "w", encoding="utf-8", newline="\n") as f:
            json.dump({"strings": data}, f, ensure_ascii=False, indent=1)
    return run_lint(book, files["pairs"], os.path.join(book.build, "lint_report.md"), extra,
                    mono=files["mono"] if mono else None)


# ---------------------------------------------------------------- build

def fonts(book: books.Book, translations: list[str], get=None) -> dict:
    """Шрыфты кнігі з Google Fonts: {"paths", "title", "text", "missing", "title_missing", "unchecked"}.

    text — ланцужок тэксту для Typst: «text», потым «extra» (без «text» першым ідзе
    шрыфт Typst па змаўчанні); title — «title» (у вёрстцы за імі ідзе ланцужок
    тэксту: Typst бярэ знак з наступнага шрыфту, калі ў папярэднім яго няма). missing — знакі
    тэксту, назваў і беларускага набору, якіх няма ні ў адным шрыфце ланцужка
    тэксту; title_missing — беларускія літары і знакі назвы, якіх няма ў шрыфтах
    «title» (загалоўкі будуць набраныя мяшана). unchecked — чаму пакрыццё не
    праверана («» — праверана).
    """
    from belloc.fonts import google
    spec = book.raw.get("fonts")
    out = {"paths": [], "title": [], "text": [], "missing": "", "title_missing": "", "unchecked": ""}
    if not spec:
        return out
    files = google.ensure(spec, get=get) if get else google.ensure(spec)
    out["paths"] = sorted({os.path.dirname(p) for fs in files.values() for p in fs})
    text = google.families(spec, "text")
    extra = google.families(spec, "extra")
    if extra and not text:
        text = [TYPST_DEFAULT]
    out["text"] = text + extra
    titles = google.families(spec, "title")
    out["title"] = titles
    try:
        from belloc.fonts import coverage
    except ImportError:
        out["unchecked"] = "няма fonttools"
        return out
    meta = [book.title, book.raw.get("subtitle", ""), book.raw.get("original_title", ""),
            book.raw.get("author", {}).get("name", ""), book.author_be]
    names = {c for s in meta for c in s if not c.isspace()}
    chain = [files.get(f, []) for f in out["text"]]
    builtin = [f for f in out["text"] if not files.get(f)]
    if not out["text"]:
        out["unchecked"] = f"шрыфт тэксту не зададзены («fonts.text»), Typst возьме {TYPST_DEFAULT}"
    elif builtin:
        out["unchecked"] = f"у ланцужку тэксту шрыфт, убудаваны ў Typst ({', '.join(builtin)})"
    elif chain:
        chars = set(coverage.required(texts=translations)) | names
        out["missing"] = google.chain_missing(chain, "".join(sorted(chars)))
    title_files = [files.get(f, []) for f in titles]
    if title_files and all(title_files):
        own = {c for c in coverage.BELARUSIAN if c.isalpha()} | {c for c in book.title + book.author_be
                                                                 if not c.isspace()}
        out["title_missing"] = google.chain_missing(title_files, "".join(sorted(own)))
    return out


def epubcheck_jar() -> str | None:
    for path in (os.environ.get("BELLOC_EPUBCHECK", ""),
                 os.path.join(config.local_root(), "tools", "epubcheck", "epubcheck.jar")):
        if path and os.path.isfile(path):
            return path
    return None


def build(book: books.Book, only: list[str] | None = None, draft: bool = False, epubcheck: bool = False,
          get=None) -> int:
    from belloc.documents.writers import cover as covers
    from belloc.documents.writers import epub, markdown, pdf
    only = only or list(FORMATS)
    bad = [f for f in only if f not in FORMATS + EXTRA]
    if bad:
        raise SystemExit(f"--only: {', '.join(bad)}; ёсць {', '.join(FORMATS + EXTRA)}")
    try:
        failed = check(book, quiet=True)
    except SystemExit as e:                     # няма арыгінала ў local/: --draft збірае з перакладу
        if not draft:
            raise
        _say(f"праверка прапушчаная: {e}")
        failed = 1
    if failed and not draft:
        raise SystemExit(f"ёсць памылкі — `belloc book check {book.id}` (або --draft)")
    if not draft and set(only) - {"md"}:
        for w in design(book):
            _say(w)
    ms = book.manuscript()
    trs = [book.translation(u["id"]) for u in book.units]
    stem = os.path.join(book.build, book.file_stem)
    os.makedirs(book.build, exist_ok=True)
    code = 0
    if "md" in only:
        markdown.write(ms, stem + ".md")
        _say(f"MD:   {stem}.md")
    if not set(only) & {"epub", "pdf", "cover"}:
        return code
    f = fonts(book, trs, get)
    from belloc.fonts.coverage import show
    if f["unchecked"]:
        _say(f"шрыфты: пакрыццё не праверана — {f['unchecked']}")
    if f["title_missing"]:
        _say(f"шрыфты: у «fonts.title» няма {show(f['title_missing'])} — загалоўкі і вокладка "
             f"возьмуць іх са шрыфту тэксту")
    if f["missing"]:
        _say(f"шрыфты: няма знакаў {show(f['missing'])} — дадайце шрыфт у «fonts.extra»")
        if not draft:
            return 1
        code = 1
    try:
        tf = f["title"] + (f["text"] or [TYPST_DEFAULT]) if f["title"] else None
        cv = covers.build(ms, book.raw.get("cover") or {}, title_fonts=tf, text_fonts=f["text"] or None)
    except ValueError as e:
        raise SystemExit(f"вокладка: {e}") from None
    if "cover" in only:
        _write(stem + ".cover.png", covers.png(cv, f["paths"]))
        _say(f"PNG:  {stem}.cover.png")
    if "epub" in only:
        embedded = []

        def provide(chars: str) -> list:
            from belloc.fonts import embed
            try:
                embedded[:] = embed.for_text(chars, book.raw.get("fonts"), get=get)
            except ImportError:
                raise SystemExit("EPUB: для шрыфтоў іншых пісьменстваў патрэбны fonttools") from None
            except ValueError as e:
                raise SystemExit(f"EPUB: {e}") from None
            return embedded

        epub.write(ms, stem + ".epub", cover=covers.png(cv, f["paths"]), fonts=provide)
        _say(f"EPUB: {stem}.epub")
        for e in embedded:
            _say(f"  шрыфт {e.family} ({e.script}): {len(e.chars)} знакаў, {len(e.data) // 1024} КБ")
        if epubcheck:
            code |= run_epubcheck(stem + ".epub")
    if "pdf" in only:
        warnings = pdf.write(ms, stem + ".pdf", fonts=f["text"] or None, font_paths=f["paths"],
                             cover_page=cv, title_fonts=f["title"] or None)
        _say(f"PDF:  {stem}.pdf")
        for w in warnings:
            _say(f"  Typst: {w}")
        if warnings:
            code = 1
    return code


def run_epubcheck(path: str) -> int:
    jar = epubcheck_jar()
    if not jar:
        _say("epubcheck: няма — пакладзіце epubcheck.jar у local/tools/epubcheck/ або задайце BELLOC_EPUBCHECK")
        return 1
    if not shutil.which("java"):
        _say("epubcheck: няма java")
        return 1
    r = subprocess.run(["java", "-jar", jar, "--quiet", path], capture_output=True, text=True, check=False,
                       encoding="utf-8", errors="replace")
    out = "\n".join(line for line in (r.stdout + r.stderr).splitlines()
                    if line.strip() and not line.startswith("Picked up "))   # шум JVM пра JAVA_TOOL_OPTIONS
    _say("epubcheck: " + ("без памылак" if r.returncode == 0 and not out else out or f"код {r.returncode}"))
    return 1 if r.returncode else 0


# ---------------------------------------------------------------- CLI

def add_parser(sub):
    import argparse
    p = sub.add_parser("book", help="кнігі: new, extract, split, batch, edit, check, glossary, lint, facts, style, build",
                       description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("action", choices=["new", "extract", "split", "batch", "edit", "check", "glossary", "lint",
                                      "facts", "style", "build"])
    p.add_argument("book", help="імя ў books/ або шлях (new — id кнігі «прозвішча-кніга»; "
                                "batch — дзеянне: plan|status|export|lint|apply; edit — export|apply)")
    p.add_argument("rest", nargs="*", help="batch: кніга і пачкі; edit: кніга і часткі")
    p.add_argument("--wave", type=int, help="batch: усе пачкі гэтай хвалі")
    p.add_argument("--force", action="store_true", help="batch plan/export, edit export: перазапісаць")
    p.add_argument("--dry-run", action="store_true", help="batch apply, edit apply: толькі паказаць")
    p.add_argument("--words", type=int, help="batch plan: каля колькіх слоў у пачцы (5500); пачка — раздзел ці яго частка")
    p.add_argument("--original", help="new: файл арыгінала або https://…")
    p.add_argument("--stamp", action="store_true", help="check: хэш арыгінала перакладзеным блокам")
    p.add_argument("--check", action="store_true", help="glossary: толькі праверыць, ці build/glossary.md актуальны")
    p.add_argument("--pending", action="store_true", help="facts: без пацверджаных і свежых")
    p.add_argument("--top", type=int, default=15, help="style: колькі самых доўгіх сказаў паказаць (15)")
    p.add_argument("--only", help="build: фарматы праз коску (md,epub,pdf; cover — толькі PNG вокладкі)")
    p.add_argument("--draft", action="store_true", help="build: і з памылкамі праверкі")
    p.add_argument("--epubcheck", action="store_true", help="build: праверыць EPUB праз epubcheck")
    return p


BATCH_ACTIONS = ("plan", "status", "export", "lint", "apply")


def batch(args, extra: list[str]) -> int:
    """`belloc book batch <дзеянне> <кніга> [пачкі…] [--wave N]` — пачкі кнігі (bookbatch.py)."""
    from belloc import bookbatch
    action = args.book
    if action not in BATCH_ACTIONS:
        raise SystemExit(f"book batch: дзеянне — {'|'.join(BATCH_ACTIONS)}, а не «{action}»")
    if not args.rest:
        raise SystemExit(f"book batch {action}: пазначце кнігу")
    book = books.load(args.rest[0])
    # імёны пачак пасля опцыі (`--wave 2 ch02-c`) argparse аддае ў extra: вяртаем іх у спіс
    # пачак; у lint астатняе ў extra — опцыі лінтэра
    known = set(bookbatch.spec(book)) if action not in ("plan", "status") else set()
    moved = [w for w in extra if w in known]
    extra = [w for w in extra if w not in known]
    if extra and action != "lint":
        raise SystemExit(f"невядомыя аргументы: {' '.join(extra)}")
    if action == "plan":
        return bookbatch.plan(book, bookbatch.WORDS if args.words is None else args.words, args.force)
    if action == "status":
        return bookbatch.status(book)
    names = bookbatch.names_of(book, args.rest[1:] + moved, args.wave)
    if not names:
        raise SystemExit(f"book batch {action}: пазначце пачкі або --wave N")
    if action == "export":
        return bookbatch.export(book, names, args.force)
    if action == "apply":
        return bookbatch.apply(book, names, args.dry_run)
    return bookbatch.lint(book, names, extra)


def edit(args, extra: list[str]) -> int:
    """`belloc book edit export|apply <кніга> <частка…>` — рэдактура (bookedit.py)."""
    from belloc import bookedit
    action = args.book
    if action not in ("export", "apply"):
        raise SystemExit(f"book edit: дзеянне — export|apply, а не «{action}»")
    if not args.rest:
        raise SystemExit(f"book edit {action}: пазначце кнігу і часткі")
    if extra:
        raise SystemExit(f"невядомыя аргументы: {' '.join(extra)}")
    book = books.load(args.rest[0])
    if action == "export":
        return bookedit.export(book, args.rest[1:], args.force)
    return bookedit.apply(book, args.rest[1:], args.dry_run)


def run(args, extra: list[str]) -> int:
    if args.action == "batch":
        return batch(args, extra)
    if args.action == "edit":
        return edit(args, extra)
    if getattr(args, "rest", None):
        raise SystemExit(f"лішнія аргументы: {' '.join(args.rest)}")
    if extra and args.action != "lint":
        raise SystemExit(f"невядомыя аргументы: {' '.join(extra)}")
    if args.action == "new":
        new(args.book, args.original)
        return 0
    book = books.load(args.book)
    if args.action == "extract":
        return extract(book)
    if args.action == "split":
        return split(book)
    if args.action == "check":
        return check(book, args.stamp)
    if args.action == "glossary":
        from belloc import glossary
        return glossary.run(book.glossaries, os.path.join(book.build, "glossary.md"), book.title, args.check)
    if args.action == "lint":
        return lint(book, extra)
    if args.action == "style":
        from belloc import bookstyle
        return bookstyle.run(book, args.top)
    if args.action == "facts":
        from belloc import facts
        return facts.run(book.local_path("facts.json"), lambda: facts_units(book), args.pending)
    only = [x.strip() for x in args.only.split(",")] if args.only else None
    return build(book, only, args.draft, args.epubcheck)

