"""Праўкі арыгінала local/…/_all.md пасля extract: зноска на надмагіллі, дата пад подпісам, калантытул p508."""
import re
import sys

path = sys.argv[1]
s = open(path, encoding="utf-8").read()

# 1. зноска [^n4-1] — не ў p16, а ў p19 (знак *) пасля «מת»)
m = re.search(r"\n\[\^n4-1\]: [^\n]*\n", s)
note = m.group(0)
s = s.replace(note, "\n", 1)
s = s.replace("מרדכי׳לי[^n4-1]).", "מרדכי׳לי\").", 1)
old19 = "ובג׳ שבט מת*)."
assert old19 in s
s = s.replace(old19, "ובג׳ שבט מת[^n4-1].\n" + note.rstrip("\n"), 1)

# 2. p24: дата пад подпісам — абзац, не зноска
s, k = re.subn(r"\[\^n5-1\]: (אודיסא\.[^\n]*)", r"\1", s, count=1)
assert k == 1
open(path, "w", encoding="utf-8", newline="\n").write(s)
print("ok")

# 3. p508 «## רשומות.» — калантытул, які не зняў strip_running (стар. 71): блок выкінуць, а абзац,
#    які ён разарваў (p507 + p509), зліць. Нумары блокаў — пасля extract з book/pdf-headings (#19).
s = open(path, encoding="utf-8").read()
m = re.search(r"(<!-- p507: [^>]*-->\n\n)(.*?)\n\n<!-- p508: 71 -->\n\n## רשומות\.\n\n<!-- p509: 71 -->\n\n(.*?)\n\n",
              s, re.S)
if m:
    s = s[:m.start()] + m.group(1) + m.group(2) + " " + m.group(3) + "\n\n" + s[m.end():]
    open(path, "w", encoding="utf-8", newline="\n").write(s)
    print("ok: p508")
