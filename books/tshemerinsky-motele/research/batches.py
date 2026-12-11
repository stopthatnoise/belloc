"""Пачкі перакладу Моталя: дзяленне частак на пачкі і зборка назад.

    python -I batches.py make  <book_dir> <local_dir> [--words 1700]
    python -I batches.py merge <book_dir> <local_dir>
    python -I batches.py nbsp  <book_dir>

make:  local/work/<частка>-<літара>.src.md (арыгінал пачкі) і .md (пазнакі з translation/
       для перакладу), work/batches.json — спіс пачак з id блокаў.
merge: пераклад з work/*.md (без .src) → у translation/<частка>.md па пазнаках блокаў.
nbsp:  звычайны прабел перад «—» → неразрыўны ва ўсіх translation/*.md.
"""
import json
import os
import re
import sys

MARK = re.compile(r"^<!--\s*(p\d+[a-z]?)(?:\s+#[^\s:>]*)?(?:\s*:\s*.*?)?\s*-->[ \t]*$", re.M)


def blocks(text):
    """Тэкст → [(id, радок пазнакі, цела)]."""
    out = []
    ms = list(MARK.finditer(text))
    for i, m in enumerate(ms):
        end = ms[i + 1].start() if i + 1 < len(ms) else len(text)
        out.append((m.group(1), m.group(0), text[m.end():end].strip("\n")))
    return out


def write(path, items):
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        f.write("\n\n".join(mark + ("\n\n" + body if body else "") for _, mark, body in items) + "\n")


def make(book, local, words=1700):
    book_json = json.load(open(os.path.join(book, "book.json"), encoding="utf-8"))
    work = os.path.join(local, "work")
    os.makedirs(work, exist_ok=True)
    plan = []
    for unit in book_json["units"]:
        uid = unit["id"]
        src = blocks(open(os.path.join(local, "source", uid + ".md"), encoding="utf-8").read())
        dst = {b[0]: b for b in blocks(open(os.path.join(book, "translation", uid + ".md"), encoding="utf-8").read())}
        todo = [b for b in src if not dst[b[0]][2]]
        if not todo:
            continue
        total = sum(len(b[2].split()) for b in todo)
        n = max(1, round(total / words))
        size = total / n
        groups, cur, acc = [], [], 0
        for b in todo:
            cur.append(b)
            acc += len(b[2].split())
            if acc >= size * (len(groups) + 1) and len(groups) < n - 1:
                groups.append(cur)
                cur = []
        if cur:
            groups.append(cur)
        for k, g in enumerate(groups):
            name = f"{uid}-{chr(ord('a') + k)}"
            write(os.path.join(work, name + ".src.md"), g)
            write(os.path.join(work, name + ".md"), [dst[b[0]] for b in g])
            plan.append({"batch": name, "unit": uid, "first": g[0][0], "last": g[-1][0],
                         "blocks": len(g), "words": sum(len(b[2].split()) for b in g)})
    json.dump(plan, open(os.path.join(work, "batches.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    for p in plan:
        print(p)


def merge(book, local):
    work = os.path.join(local, "work")
    plan = json.load(open(os.path.join(work, "batches.json"), encoding="utf-8"))
    by_unit = {}
    for p in plan:
        path = os.path.join(work, p["batch"] + ".md")
        got = {b[0]: b for b in blocks(open(path, encoding="utf-8").read()) if b[2]}
        by_unit.setdefault(p["unit"], {}).update(got)
    for uid, got in by_unit.items():
        path = os.path.join(book, "translation", uid + ".md")
        items = blocks(open(path, encoding="utf-8").read())
        merged = [(i, m, got[i][2] if i in got else body) for i, m, body in items]
        write(path, merged)
        empty = sum(1 for _, _, body in merged if not body)
        print(uid, "блокаў:", len(merged), "пустых:", empty)


def nbsp(book):
    tdir = os.path.join(book, "translation")
    for name in sorted(os.listdir(tdir)):
        path = os.path.join(tdir, name)
        s = open(path, encoding="utf-8").read()
        t = re.sub(r"(?<=\S) —", " —", s)
        if t != s:
            open(path, "w", encoding="utf-8", newline="\n").write(t)
            print(name, "nbsp")


if __name__ == "__main__":
    cmd = sys.argv[1]
    if cmd == "make":
        words = int(sys.argv[sys.argv.index("--words") + 1]) if "--words" in sys.argv else 1700
        make(sys.argv[2], sys.argv[3], words)
    elif cmd == "merge":
        merge(sys.argv[2], sys.argv[3])
    elif cmd == "nbsp":
        nbsp(sys.argv[2])
