"""Вёрстка Моталя пасля перакладу: разрывы абзацаў пасярэдзіне сказа, калантытулы, зноскі «*)».

    python -I fix_layout.py <book_dir> <local_dir> [--dry]

Чытальнік PDF рэжа абзац на мяжы старонкі ці слупка; паралельныя пачкі
перакладалі кавалкі паасобку. Па перакладзе відаць, дзе сказ абарваны:
1. калантытул («Рэшумот», «Моталь») асобным блокам — выкінуць;
2. блок «*) …» — зноска аўтара, знака якой у тэксце няма (OCR страціў):
   у папярэдні абзац, спасылка ў канцы яго тэксту;
3. блок не канчаецца знакам канца сказа, а наступны пачынаецца з малой літары
   (і гэта не вершаваны радок: папярэдні даўжэйшы за 80 знакаў) — зліць
   (арыгінал і пераклад).
"""
import os
import re
import sys

sys.path.insert(0, os.path.dirname(__file__))
from batches import blocks, write  # noqa: E402
from fix_units import join, split_notes  # noqa: E402

HEADS = re.compile(r"^«?(Рэшумот|Моталь|Маё мястэчка Моталь)»?\.?$")
END = re.compile(r"[.!?:;…»”)\]]\s*$")
LOWER = re.compile(r"^[a-zа-яёіў(]")


def fix(book, local, dry=False):
    for unit in ("ch01", "ch02", "ch03", "ch04"):
        sp = os.path.join(local, "source", unit + ".md")
        tp = os.path.join(book, "translation", unit + ".md")
        s = {b[0]: list(b) for b in blocks(open(sp, encoding="utf-8").read())}
        t = {b[0]: list(b) for b in blocks(open(tp, encoding="utf-8").read())}
        ids = list(s)
        for i in list(ids):
            if HEADS.match(split_notes(t[i][2])[0]):
                print(f"{unit}/{i}: калантытул {t[i][2]!r}")
                ids.remove(i)
                del s[i], t[i]
        n = 0
        for i in list(ids):
            tb = split_notes(t[i][2])[0]
            if not re.match(r"^\\?\*\)", tb):
                continue
            k = ids.index(i)
            host = next((h for h in reversed(ids[:k]) if not split_notes(t[h][2])[0].startswith("#")), None)
            n += 1
            label = f"a{unit}-x{n}"
            s_note = re.sub(r"^\*\)\s*", "", s[i][2]).strip()
            t_note = "Зноска аўтара. " + re.sub(r"^\\?\*\)\s*(Зноска аўтара\.\s*)?", "", t[i][2]).strip()
            for d, note in ((s, s_note), (t, t_note)):
                text, notes = split_notes(d[host][2])
                d[host][2] = text + f"[^{label}]\n\n" + "\n\n".join(notes + [f"[^{label}]: {note}"])
            print(f"{unit}/{i}: зноска «*)» → {host} [^{label}]")
            ids.remove(i)
            del s[i], t[i]
        k = 1
        while k < len(ids):
            a, b = ids[k - 1], ids[k]
            ta, tb = split_notes(t[a][2])[0], split_notes(t[b][2])[0]
            if ta and tb and not ta.startswith("#") and not tb.startswith(("#", "\\*)", "*)")) \
                    and len(ta) > 80 and not END.search(re.sub(r"\[\^[^\]]+\]$", "", ta)) and LOWER.match(tb):
                print(f"{unit}/{a} + {b}: …{ta[-30:]!r} | {tb[:30]!r}")
                s[a][2] = join(s[a][2], s[b][2])
                t[a][2] = join(t[a][2], t[b][2])
                ids.remove(b)
                del s[b], t[b]
            else:
                k += 1
        if not dry:
            write(sp, [tuple(s[i]) for i in ids])
            write(tp, [tuple(t[i]) for i in ids])


if __name__ == "__main__":
    fix(sys.argv[1], sys.argv[2], "--dry" in sys.argv)
