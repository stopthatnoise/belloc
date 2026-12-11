"""Звесці свежы арыгінал з гатовым перакладам: блокі перакладу → групы блокаў арыгінала.

Чытальнік PDF дае блокі «як на старонцы»: абзац, разарваны старонкай, — два блокі (а радкі
верша ці спіса — і дзесяць); калантытул або нумар раздзела — асобны блок ці рэшткі ў тэксце;
зноска «*)» без знака ў тэксце — асобны блок, а знак зноскі бывае ў суседнім блоку. Пераклад
зроблены па выпраўленым арыгінале, і кожны блок перакладу памятае хэш свайго арыгінала
(`<!-- p12 #хэш -->`). Таму выпраўленні не трэба захоўваць: іх можна знайсці нанова па хэшах.

`align` ідзе па перакладзе і па арыгінале па парадку. Для кожнага блока перакладу шукае каля
бягучага месца ў арыгінале групу блокаў, якая пасля выпраўленняў дае той самы хэш:

- злучыць суседнія блокі (тэкст праз прабел, зноскі — разам) і прапусціць смецце паміж імі;
- прапусціць да SKIP блокаў смецця перад групай;
- загаловак «## II» узяць з перакладу (OCR чытае лічбы раздзелаў як «.II», «.ni», «I»);
- прыбраць калантытул, які OCR уставіў у сказ літарамі праз прабел («ר ש ו מ ו ת»);
- зноску без знака ў тэксце (подпіс, дата) зрабіць тэкстам блока;
- зноску, якой у перакладзе ў гэтым блоку няма, зняць (разам са знакам) і аддаць блоку, у
  перакладзе якога яна ёсць; туды ж — блок «*) …» паблізу: знак ставіцца на месца «*)» у
  тэксце або ў канец адной з частак групы.

Хэш правярае кожную знаходку, таму варыянт, які нічога не дае, нічога і не псуе. Блок, для
якога групы не знайшлося, бярэ ўсё да наступнага знойдзенага і трапляе ў справаздачу:
`book check` пакажа яго як «арыгінал змяніўся».
"""
from __future__ import annotations

import itertools
import re
from dataclasses import dataclass, field

from belloc.documents import Block, Note, note_kind
from belloc.documents.translation import short_hash

SKIP = 4          # колькі блокаў смецця можна прапусціць перад групай
GROUP = 6         # група, у якой можна прапусціць смецце паміж блокамі
LONG = 30         # доўгая група — толькі блокі запар (радкі верша, спіс)
NEAR = 8          # дзе шукаць адарваную зноску «*) …» пасля групы
RESYNC = 40       # як далёка шукаць наступны знойдзены блок, калі гэты не знойдзены

NUMERAL_RE = re.compile(r"#{1,6} [IVXLC]+")
NOTE_HEAD_RE = re.compile(r"^[*•.]\)\s*")        # «*)» у пачатку зноскі, як яго чытае OCR
REF_RE = re.compile(r"\[\^([^\]]+)\]")
# калантытул у сказе: пяць і больш «слоў» з адной-дзвюх літар запар (ר ש ו מ ו ת)
SPACED_RE = re.compile(r"\s(?:\S{1,2}\s+){4,}\S{1,2}(?=\s|$)")
MARKS = ("*)", "•)", ".)")       # знак зноскі ў тэксце, як яго чытае OCR
PUTS = ("{}", '"{}')             # OCR часам глытае двукоссе перад знакам: «"*)» → «.)»


@dataclass
class Report:
    matched: int = 0
    unmatched: list[str] = field(default_factory=list)      # id блокаў перакладу


def join(blocks: list[Block]) -> Block:
    """Блокі арыгінала, разарваныя старонкай, → адзін блок (тэкст праз прабел, зноскі разам)."""
    first = blocks[0]
    body = first.body
    for b in blocks[1:]:
        body = (body.rstrip() + " " + b.body.lstrip()) if body else b.body
    notes = [n for b in blocks for n in b.notes]
    return Block(first.id, body, first.anchor, notes)


def _drop_refs(body: str, labels: set[str]):
    """Тэкст без знакаў гэтых зносак — у двух варыянтах (OCR глытае двукоссе разам са знакам)."""
    yield "".join(REF_RE.sub(lambda m: "" if m[1] in labels else m[0], body))
    yield "".join(REF_RE.sub(lambda m: '"' if m[1] in labels else m[0], body))


def _put(parts: list[Block], label: str):
    """Тэкст групы са знакам зноскі: на месцы «*)» або ў канцы адной з частак."""
    texts = [p.body for p in parts]
    for i, text in enumerate(texts):
        for mark in MARKS:
            if mark in text:
                for put in PUTS:
                    yield join([*parts[:i], Block("", text.replace(mark, put.format(f"[^{label}]"), 1)),
                                *parts[i + 1:]]).body
    for i, text in enumerate(texts):
        yield join([*parts[:i], Block("", text.rstrip() + f"[^{label}]"), *parts[i + 1:]]).body


def _variants(parts: list[Block], t: Block, near: list[Block], stash: dict[str, Note]):
    """Выпраўленні кандыдата, ад простага да складанага: (блок, зноскі, што аддаць, id блокаў-зносак)."""
    b = join(parts)
    yield b, {}, []
    want = set(t.refs)
    bodies = [b.body]
    clean = SPACED_RE.sub("", b.body)
    if clean != b.body:
        bodies.append(clean)
        yield Block(b.id, clean, b.anchor, list(b.notes)), {}, []
    for body in bodies:
        refs = set(REF_RE.findall(body))
        loose = [n for n in b.notes if n.label not in refs]
        kept = [n for n in b.notes if n.label in refs]
        if loose:       # зноска без знака: подпіс, дата — тэкст блока
            for sep in ("\n\n", " "):
                text = body + "".join((sep if body else "") + n.text for n in loose)
                yield Block(b.id, text, b.anchor, kept), {}, []
        extra = refs - want if t.orig_hash else set()
        if extra and not want & extra:       # чужая зноска: зняць і аддаць далей
            give = {n.label: n for n in b.notes if n.label in extra}
            for text in _drop_refs(body, extra):
                yield Block(b.id, text, b.anchor, [n for n in b.notes if n.label not in extra]), give, []
        ours = {n.label for n in t.notes if note_kind(n.text) == "translator"}   # нашы зноскі
        for label in [r for r in t.refs if r not in refs and r not in ours][:1]:
            sources = [(stash[label], None)] if label in stash else []
            sources += [(Note(label, text), nb.id) for nb in near if not nb.notes and nb.body
                        for text in dict.fromkeys([NOTE_HEAD_RE.sub("", nb.body).strip(), nb.body])]
            for note, nid in sources:
                cleaned = body != b.body          # той жа выбар, што для ўсёй групы
                ps = [Block(p.id, SPACED_RE.sub("", p.body) if cleaned else p.body, p.anchor, p.notes)
                      for p in parts]
                for text in _put(ps, label):
                    yield Block(b.id, text, b.anchor, list(b.notes) + [note]), {}, [nid] if nid else []


def _groups(src: list[Block], s: int):
    """Групы, што пачынаюцца з src[s]: (часткі, канец)."""
    for e in range(s + 1, min(s + GROUP, len(src)) + 1):
        rest = src[s + 1:e]
        for k in range(len(rest), 0, -1):
            for keep in itertools.combinations(rest, k):
                if keep[-1] is rest[-1]:
                    yield [src[s], *keep], e
        if not rest:
            yield [src[s]], e
    for e in range(s + GROUP + 1, min(s + LONG, len(src)) + 1):
        yield src[s:e], e


def _match(t: Block, src: list[Block], p: int, stash: dict[str, Note], skip: int = SKIP):
    """Група для блока перакладу t не далей за SKIP ад p: (блок, канец, зноскі аддаць, id зносак)."""
    want = t.orig_hash
    if not want:
        return None
    numeral = NUMERAL_RE.fullmatch(t.body.strip())
    for s in range(p, min(p + skip + 1, len(src))):
        if numeral and (src[s].kind == "heading" or len(src[s].body) < 12):
            b = Block(src[s].id, t.body.strip(), src[s].anchor)
            if short_hash(b) == want:
                return b, s + 1, {}, []
        for parts, e in _groups(src, s):
            skipped = [b for b in src[s:e] if b not in parts]       # зноска магла застацца паміж часткамі
            for v, give, used in _variants(parts, t, skipped + src[e:e + NEAR], stash):
                if short_hash(v) == want:
                    return v, e, give, used
    return None


def align(source: list[Block], translation: list[Block]) -> tuple[list[Block], Report]:
    """Свежы арыгінал часткі → блокі з id перакладу. Вяртае (арыгінал, справаздача)."""
    out: list[Block] = []
    rep = Report()
    used: set[str] = set()
    stash: dict[str, Note] = {}
    src = list(source)
    p = k = 0
    while k < len(translation):
        t = translation[k]
        src = [b for b in src if b.id not in used]
        m = _match(t, src, p, stash)
        if m:
            b, p, give, ids = m
            stash.update(give)
            for label in t.refs:
                stash.pop(label, None)
            if ids:
                used.update(ids)
                p -= sum(1 for x in src[:p] if x.id in ids)
            b.id = t.id
            out.append(b)
            rep.matched += 1
            k += 1
            continue
        # не знайшлося: усё да наступнага блока перакладу, які знаходзіцца
        end = min(p + 1, len(src))
        if k + 1 < len(translation):
            for s in range(p + 1, min(p + RESYNC, len(src))):
                if _match(translation[k + 1], src, s, stash, skip=0):
                    end = s
                    break
        b = join(src[p:end]) if end > p else Block(t.id, "")
        b.id = t.id
        out.append(b)
        rep.unmatched.append(t.id)
        p = end
        k += 1
    return out, rep
