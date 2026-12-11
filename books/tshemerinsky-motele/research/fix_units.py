"""Праўкі частак Моталя пасля split (арыгінал і пераклад разам, па id блокаў).

    python -I fix_units.py <book_dir> <local_dir> [--dry]

1. Калантытулы, што не зняў чытальнік PDF, і OCR-смецце (`# I` пасярэдзіне сказа) —
   блок выкідаецца з арыгінала і перакладу. Калі папярэдні блок арыгінала абарваны
   (не канчаецца знакам канца сказа), ён зліваецца з наступным — у арыгінале і ў перакладзе.
2. Рымскія лічбы раздзелаў — заўсёды загаловак `## N` (у арыгінале OCR дае абзац `.III`).
   У перакладзе — тая ж лічба загалоўкам.
Id блокаў не перанумароўваюцца: пасля выкідання застаюцца пропускі (p114, p116).
"""
import os
import re
import sys

sys.path.insert(0, os.path.dirname(__file__))
from batches import blocks, write  # noqa: E402

DROP = {  # частка → id: калантытулы і смецце
    "ch02": ["p115"],
    "ch03": ["p48", "p117", "p225", "p374"],
    "ch04": ["p74", "p90", "p207", "p256"],
}
NUMERALS = {  # частка → id: правільная лічба
    "ch02": {"p5": "I", "p18": "II", "p55": "III", "p89": "IV", "p101": "V", "p200": "VI"},
    "ch03": {"p3": "I", "p45": "II", "p76": "III", "p90": "IV", "p121": "V", "p176": "VI", "p348": "VII"},
    "ch04": {"p3": "I", "p92": "II", "p208": "III", "p286": "IV"},
}
DATELINES = {"ch04": ["p413"]}
END = re.compile(r"[.!?:…»\"״)׳'”]\s*$|\.\.\.\s*$")


def body_text(body):
    """Цела блока без азначэнняў зносак."""
    return "\n".join(ln for ln in body.split("\n") if not ln.startswith("[^")).strip()


def split_notes(body):
    lines = body.split("\n")
    text = [ln for ln in lines if not ln.startswith("[^")]
    notes = [ln for ln in lines if ln.startswith("[^")]
    return "\n".join(text).strip(), notes


def join(a, b):
    ta, na = split_notes(a)
    tb, nb = split_notes(b)
    out = ta.rstrip() + " " + tb.lstrip()
    notes = na + nb
    return out + ("\n\n" + "\n\n".join(notes) if notes else "")


def fix(book, local, dry=False):
    for unit in sorted(set(DROP) | set(NUMERALS)):
        sp = os.path.join(local, "source", unit + ".md")
        tp = os.path.join(book, "translation", unit + ".md")
        src = blocks(open(sp, encoding="utf-8").read())
        dst = {b[0]: b for b in blocks(open(tp, encoding="utf-8").read())}
        ids = [b[0] for b in src]
        s = {b[0]: list(b) for b in src}
        t = {i: list(dst[i]) for i in ids}
        drop = list(DROP.get(unit, []))
        for i in ids:   # калантытулы: кароткі блок «רשומות» / «עיירתי מוטילי» (OCR рэжа літары прабеламі)
            flat = re.sub(r"[\s.•]", "", s[i][2])
            if len(s[i][2]) < 30 and not s[i][2].startswith("#") and i not in drop \
                    and re.search(r"רשו[מפ]ות|עי?ירתי", flat):
                drop.append(i)
        for i in drop:
            if i not in s:
                continue
            k = ids.index(i)
            prev_id = ids[k - 1] if k > 0 else None
            next_id = ids[k + 1] if k + 1 < len(ids) else None
            print(f"{unit}/{i}: выкінуць {s[i][2][:40]!r}")
            ids.remove(i)
            del s[i], t[i]
            if prev_id and next_id and not END.search(body_text(s[prev_id][2])) \
                    and not s[next_id][2].startswith("#"):
                print(f"  зліць {prev_id} + {next_id}")
                s[prev_id][2] = join(s[prev_id][2], s[next_id][2])
                t[prev_id][2] = join(t[prev_id][2], t[next_id][2])
                ids.remove(next_id)
                del s[next_id], t[next_id]
        # аўтарскія зноскі, якія чытальнік пакінуў асобным блокам «*) …»: знак «*)» у блоку
        # вышэй (да 10 блокаў) → [^aN], тэкст зноскі — у той блок (арыгінал і пераклад)
        n = 0
        for i in list(ids):
            if not s[i][2].startswith("*)"):
                continue
            k = ids.index(i)
            host = next((h for h in reversed(ids[max(0, k - 10):k]) if "*)" in s[h][2]), None)
            if host is None or "*)" not in t[host][2]:
                print(f"{unit}/{i}: зноска «*)» без знака ў арыгінале ці перакладзе — пакінута")
                continue
            n += 1
            label = f"a{unit}-{n}"
            s_note = s[i][2][2:].strip()
            t_note = re.sub(r"^\*\)\s*", "", t[i][2]).strip()
            if not t_note.startswith("Зноска аўтара"):
                t_note = "Зноска аўтара. " + t_note.removeprefix("Зноска аўтара.").strip()
            s[host][2] = s[host][2].replace("*)", f"[^{label}]", 1) + f"\n\n[^{label}]: {s_note}"
            t[host][2] = t[host][2].replace("*)", f"[^{label}]", 1) + f"\n\n[^{label}]: {t_note}"
            print(f"{unit}/{i}: зноска → {host} [^{label}]")
            ids.remove(i)
            del s[i], t[i]
        # радок месца і даты пад тэкстам, які чытальнік лічыць зноскай (дробны кегль) — абзац
        for i in DATELINES.get(unit, []):
            if i in s and s[i][2].startswith("[^"):
                s[i][2] = re.sub(r"^\[\^[^\]]+\]:\s*", "", s[i][2])
                t[i][2] = re.sub(r"^\[\^[^\]]+\]:\s*(Зноска аўтара\.\s*)?", "", t[i][2])
                print(f"{unit}/{i}: радок даты → абзац")
        for i, num in NUMERALS.get(unit, {}).items():
            if i in s:
                s[i][2] = "## " + num
                t[i][2] = "## " + num if t[i][2] else ""
        if not dry:
            write(sp, [tuple(s[i]) for i in ids])
            write(tp, [tuple(t[i]) for i in ids])


if __name__ == "__main__":
    fix(sys.argv[1], sys.argv[2], "--dry" in sys.argv)
