"""Шрыфты з Google Fonts па патрэбе: local/fonts/<сямейства>/, у рэпазіторый не трапляюць.

Кніга называе два сямействы (book.json "fonts"): для назваў (вокладка,
загалоўкі) і для чытання; плюс дадатковыя для іншых пісьменстваў у тэксце
(іўрыт у Моталі). Кожнае — радок або спіс па парадку (запасныя ідуць следам).

    "fonts": {"title": "Cormorant Garamond", "text": "Noto Serif",
              "extra": ["Noto Serif Hebrew"]}

Файлы — статычныя TTF па вагах і нахіле праз CSS API Google Fonts (без
браўзера сервер аддае TTF). Шрыфты, убудаваныя ў Typst (Libertinus Serif, New
Computer Modern, DejaVu Sans Mono), не спампоўваюцца.

Зборка (`belloc book build`, bookcmd.fonts) спампоўвае сямействы праз ensure,
дае папкі Typst як font_paths, «title» — як title_fonts, «text» і «extra» — як
ланцужок тэксту і правярае яго праз chain_missing да вёрсткі.

Праверка (chain_missing): кожны знак тэксту і беларускага набору мусіць быць
хоць у адным шрыфце ланцужка па парадку — іначай у вёрстцы будзе квадрат.
"""
from __future__ import annotations

import os
import re
import shutil
import urllib.error
import urllib.request

from belloc import config

CSS_API = "https://fonts.googleapis.com/css2"
FILE_HOST = "https://fonts.gstatic.com/"
BUILTIN = {"Libertinus Serif", "New Computer Modern", "New Computer Modern Math", "DejaVu Sans Mono"}
FAMILY_RE = re.compile(r"^(?=.{1,61}$)[A-Za-z0-9]+( [A-Za-z0-9]+)*$")   # словы праз адзін прабел
FACE_RE = re.compile(r"@font-face\s*\{(.*?)\}", re.S)
ROLES = ("title", "text", "extra")
# па чарзе ад поўнага набору да адной вагі — не ўсе сямействы маюць 700, курсіў і тлусты курсіў
VARIANTS = ("ital,wght@0,400;0,700;1,400;1,700", "ital,wght@0,400;0,700;1,400", "wght@400;700",
            "ital@0;1", "")


def problems(spec) -> list[str]:
    """Памылкі «fonts» у book.json."""
    if spec is None:
        return []
    if not isinstance(spec, dict):
        return ["«fonts» — аб'ект з title, text, extra"]
    out = []
    for key, value in spec.items():
        if key not in ROLES:
            out.append(f"«fonts.{key}»: невядома; ёсць {', '.join(ROLES)}")
            continue
        names = [value] if isinstance(value, str) else value
        if not isinstance(names, list) or not names or not all(isinstance(n, str) and FAMILY_RE.match(n)
                                                                for n in names):
            out.append(f"«fonts.{key}» — назва сямейства Google Fonts або спіс назваў")
    return out


def families(spec: dict | None, role: str) -> list[str]:
    value = (spec or {}).get(role) or []
    return [value] if isinstance(value, str) else list(value)


def folder(family: str, root: str | None = None) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", family.lower()).strip("-")
    return os.path.join(root or os.path.join(config.local_root(), "fonts"), slug)


def _get(url: str) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": "belloc"})
    with urllib.request.urlopen(req, timeout=60) as r:
        return r.read()


def faces(css: str) -> list[tuple[str, int, str]]:
    """CSS Google Fonts → [(нахіл normal|italic, вага, URL TTF)]."""
    out = []
    for body in FACE_RE.findall(css):
        style = re.search(r"font-style:\s*(\w+)", body)
        weight = re.search(r"font-weight:\s*(\d+)", body)
        url = re.search(r"src:\s*url\(([^)]+)\)", body)
        if url and url.group(1).startswith(FILE_HOST) and url.group(1).endswith((".ttf", ".otf")):
            out.append((style.group(1) if style else "normal", int(weight.group(1)) if weight else 400, url.group(1)))
    return out


def fetch(family: str, root: str | None = None, get=_get) -> list[str]:
    """Спампоўвае сямейства (калі яшчэ няма); вяртае файлы. Убудаваныя ў Typst — [].

    Сямейства спампоўваецца ў часовую папку і пераносіцца на месца цалкам, таму
    папка ў кэшы — заўсёды поўны набор, і наступны выклік бярэ файлы з дыска.
    Памылка сеткі — ValueError з назвай сямейства.
    """
    if not FAMILY_RE.match(family):
        raise ValueError(f"назва шрыфту «{family}»: лацінскія літары і лічбы, словы праз адзін прабел")
    if family in BUILTIN:
        return []
    d = folder(family, root)
    if os.path.isdir(d):
        return sorted(os.path.join(d, n) for n in os.listdir(d) if n.endswith((".ttf", ".otf")))
    try:
        css, last = None, None
        for axes in VARIANTS:
            query = family.replace(" ", "+") + (f":{axes}" if axes else "")
            try:
                css = get(f"{CSS_API}?family={query}").decode("utf-8")
                break
            except urllib.error.HTTPError as e:      # 400 — такіх вагаў/курсіву няма; спрабуем менш
                last = e
                if e.code != 400:
                    raise
        if css is None:
            raise ValueError(f"шрыфту «{family}» няма ў Google Fonts ({last})")
        found = faces(css)
        if not found:
            raise ValueError(f"Google Fonts не даў TTF для «{family}»")
        tmp = d + ".part"
        shutil.rmtree(tmp, ignore_errors=True)       # рэшткі перапыненай спампоўкі
        os.makedirs(tmp)
        stem, seen = os.path.basename(d), {}
        for style, weight, url in found:
            name = f"{stem}-{weight}{'i' if style == 'italic' else ''}"
            seen[name] = seen.get(name, 0) + 1       # некалькі файлаў на вагу (unicode-range) — нумар
            name += f"-{seen[name]}" if seen[name] > 1 else ""
            with open(os.path.join(tmp, name + os.path.splitext(url)[1]), "wb") as f:
                f.write(get(url))
        os.replace(tmp, d)
    except (urllib.error.URLError, TimeoutError) as e:
        raise ValueError(f"не ўдалося спампаваць шрыфт «{family}»: {e}") from e
    return sorted(os.path.join(d, n) for n in os.listdir(d))


def ensure(spec: dict | None, root: str | None = None, get=_get) -> dict[str, list[str]]:
    """Усе сямействы кнігі на дыску: {сямейства → файлы} (убудаваныя ў Typst — [])."""
    out: dict[str, list[str]] = {}
    for role in ROLES:
        for family in families(spec, role):
            if family not in out:
                out[family] = fetch(family, root, get)
    return out


def chain_missing(chain: list[list[str]], chars: str) -> str:
    """Знакі, якіх няма ні ў адным шрыфце ланцужка (спіс файлаў па сямействах)."""
    from belloc.fonts.coverage import missing

    lack = chars
    for files in chain:
        for path in files:
            if not lack:
                return ""
            lack = missing(path, lack)
    return lack
