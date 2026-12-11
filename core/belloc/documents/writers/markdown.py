"""Markdown: адзін файл кнігі.

Назва кнігі — «#», загалоўкі тэксту — на ўзровень ніжэй (максімум «######»).
Зноскі — Markdown-зноскі са скразнымі нумарамі [^1] … [^N], азначэнні пасля
свайго блока. Выявы — images/<імя> побач з файлам, з тым жа апісаннем (alt):
файл часта чытаюць без выяў. У канцы — «Пра выданне» з пазнакай «нейрапераклад».
"""
from __future__ import annotations

import os
import re
import shutil

from belloc.documents import IMAGE_RE, NOTE_REF_RE
from belloc.documents.writers import Manuscript, colophon

HEADING_RE = re.compile(r"^(#{1,6})([ \t]+)")


def _escape(text: str) -> str:
    return re.sub(r"([\\`*_\[\]<>#|])", r"\\\1", text)


def render(ms: Manuscript) -> str:
    ms.check()
    numbers = ms.note_numbers()
    images = ms.images()
    out = [f"# {_escape(ms.title)}"]
    if ms.subtitle:
        out.append(f"*{_escape(ms.subtitle)}*")
    if ms.author.get("be"):
        out.append(f"**{_escape(ms.author['be'])}**")
    for part, blocks in ms.parts:
        for b in blocks:
            body = NOTE_REF_RE.sub(lambda m: f"[^{numbers[(part, m.group(1))]}]", b.body)
            m = HEADING_RE.match(body)
            if m:
                body = "#" * min(len(m.group(1)) + 1, 6) + body[len(m.group(1)):]
            img = IMAGE_RE.match(body)
            if img:
                src = img["src"] or img["src2"]
                body = f"![{img['alt']}]({images[src]})" + (f" {img['rest'].strip()}" if img["rest"].strip() else "")
            chunk = [body] if body else []
            for n in b.notes:
                text = NOTE_REF_RE.sub(lambda m: f"[^{numbers.get((part, m.group(1)), m.group(1))}]", n.text)
                chunk.append(f"[^{numbers[(part, n.label)]}]: " + text.replace("\n", "\n    ").replace("\n    \n", "\n\n"))
            if chunk:
                out.append("\n\n".join(chunk))
    out.append("## Пра выданне")
    out.append("  \n".join(f"{label}: {_escape(value)}" for label, value in colophon(ms)))
    return "\n\n".join(out) + "\n"


def write(ms: Manuscript, path: str) -> str:
    """Піша файл і images/ побач з ім; вяртае шлях."""
    text = render(ms)
    folder = os.path.dirname(os.path.abspath(path))
    os.makedirs(folder, exist_ok=True)
    for src, name in ms.images().items():
        dst = os.path.join(folder, *name.split("/"))
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        shutil.copyfile(ms.image_path(src), dst)
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        f.write(text)
    return path
