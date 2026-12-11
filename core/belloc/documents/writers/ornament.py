"""Вектарныя кампазіцыі для вокладкі: генератыўны ўзор з графічных прымітываў.

Для кніг, у якіх няма сваёй выявы і партрэта аўтара: лепш геаметрыя, чым пустое поле
(docs/new-book.md, «Вокладка і шрыфты»). Без выяў, згенераваных ШІ: узор малюе
алгарытм з фігур Typst (кругі, лініі, крывыя, прамавугольнікі), колеры — з прэсэта.

    "cover": {"ornament": {"seed": 3}}                # варыянт 3 гэтай кнігі
    "cover": {"ornament": {"seed": 3, "style": "flow"}}   # стыль зададзены, параметры — з seed

Узор свой у кожнай кнігі: генератар пачынаецца з ключа (назва і аўтар кнігі) і
seed. Той жа ключ і seed — заўсёды той жа ўзор (зборка паўтараецца); іншы seed —
іншы варыянт: стыль (калі не зададзены), колькасць, маштаб, фокус, рытм, таўшчыня.
Варыянты для выбару — некалькі seed побач (`book build --only cover`).

Стылі (STYLES): orbits — кругі вакол некалькіх фокусаў; field — раўніна і свяціла;
halftone — растр кропак па полі; flow — лініі плыні з сумы сінусоід; truchet — пліткі
з дуг; rays — праменні; bars — рытм палос. Кампазіцыя — квадрат SIDE у цэнтры месца
для выявы; main — асноўны колер (акцэнт), second — другі (колер тэксту), #rrggbb.
"""
from __future__ import annotations

import hashlib
import math
import random

SIDE = 70.0      # мм
MAX_SEED = 10_000


def _c(color: str, alpha: int = 0) -> str:
    c = f'rgb("{color}")'
    return f"{c}.transparentize({alpha}%)" if alpha else c


def _mm(v: float) -> str:
    return f"{v:.2f}mm"


def _pt(v: float) -> str:
    return f"{v:.2f}pt"


def _circle(cx, cy, r, stroke="none", fill="none") -> str:
    return (f"#place(top + left, dx: {_mm(cx - r)}, dy: {_mm(cy - r)}, "
            f"circle(radius: {_mm(r)}, stroke: {stroke}, fill: {fill}))")


def _line(x1, y1, x2, y2, stroke) -> str:
    return (f"#place(top + left, line(start: ({_mm(x1)}, {_mm(y1)}), "
            f"end: ({_mm(x2)}, {_mm(y2)}), stroke: {stroke}))")


def _rect(x, y, w, h, fill) -> str:
    return f"#place(top + left, dx: {_mm(x)}, dy: {_mm(y)}, rect(width: {_mm(w)}, height: {_mm(h)}, fill: {fill}))"


def _path(points, stroke) -> str:
    """Ломаная па кропках адной фігурай (curve) — танней за асобныя лініі."""
    head = f"curve.move(({_mm(points[0][0])}, {_mm(points[0][1])}))"
    rest = ", ".join(f"curve.line(({_mm(x)}, {_mm(y)}))" for x, y in points[1:])
    return f"#place(top + left, curve(stroke: {stroke}, {head}, {rest}))"


def _inside(x, y) -> bool:
    return 0 <= x <= SIDE and 0 <= y <= SIDE


# ---------------------------------------------------------------- стылі
# Кожны стыль: (rnd, main, second) → спіс фігур. Усе параметры — з rnd.

def orbits(rnd: random.Random, main: str, second: str) -> list[str]:
    """Канцэнтрычныя кругі вакол 1–3 фокусаў; дзе кругі перакрываюцца — муар."""
    out = []
    foci = rnd.randint(1, 3)
    for f in range(foci):
        cx = SIDE * (0.5 if foci == 1 else rnd.uniform(0.25, 0.75))
        cy = SIDE * (0.5 if foci == 1 else rnd.uniform(0.25, 0.75))
        step = SIDE * rnd.uniform(0.03, 0.07)
        far = max(math.hypot(cx - x, cy - y) for x in (0, SIDE) for y in (0, SIDE))
        limit = min(far, SIDE * rnd.uniform(0.3, 0.5))
        every = rnd.randint(2, 4)
        k = 1
        while k * step <= limit:
            accent = k % every == 0
            w = rnd.uniform(0.7, 1.3) if accent else rnd.uniform(0.25, 0.5)
            out.append(_circle(cx, cy, k * step,
                               stroke=f"{_pt(w)} + {_c(main) if accent else _c(second, 45)}"))
            k += 1
        if rnd.random() < 0.6:
            out.append(_circle(cx, cy, step * rnd.uniform(0.3, 0.8), fill=_c(main)))
    return out


def field(rnd: random.Random, main: str, second: str) -> list[str]:
    """Свяціла над раўнінай: лініі гарызонту з перспектывай, часам пагоркі-хвалі."""
    c = SIDE / 2
    horizon = SIDE * rnd.uniform(0.45, 0.62)
    r = SIDE * rnd.uniform(0.09, 0.2)
    sx = SIDE * rnd.uniform(0.3, 0.7)
    sy = horizon - r * rnd.uniform(0.3, 1.4)
    out = [_circle(sx, sy, r, fill=_c(main, rnd.choice((0, 10, 25))))]
    n = rnd.randint(6, 13)
    hilly = rnd.random() < 0.5
    for i in range(n):
        t = i / (n - 1)
        y = horizon + (SIDE - horizon) * 0.95 * t ** rnd.choice((1.0, 1.4, 1.8)) + 0.5
        half = SIDE / 2 * (0.25 + 0.75 * t)
        stroke = f"{_pt(0.35 + 0.6 * t)} + {_c(second, 15)}"
        if hilly:
            amp, period, phase = SIDE * 0.015 * (1 - t), SIDE * rnd.uniform(0.3, 0.6), rnd.uniform(0, 6.3)
            pts = [(c - half + 2 * half * s / 24,
                    y + amp * math.sin(2 * math.pi * (2 * half * s / 24) / period + phase)) for s in range(25)]
            out.append(_path(pts, stroke))
        else:
            out.append(_line(c - half, y, c + half, y, stroke))
    return out


def halftone(rnd: random.Random, main: str, second: str) -> list[str]:
    """Растр кропак: памер — з поля (радыяльнае, хвалі, градыент) з выпадковым фокусам."""
    n = rnd.randint(9, 15)
    step = SIDE / n
    fx, fy = SIDE * rnd.uniform(0.2, 0.8), SIDE * rnd.uniform(0.2, 0.8)
    kind = rnd.choice(("radial", "waves", "slope"))
    angle = rnd.uniform(0, math.pi)
    freq = rnd.uniform(1.5, 3.5)
    far = math.hypot(SIDE, SIDE)
    offset = rnd.random() < 0.5                       # шахматны зрух радоў
    out = []
    for j in range(n):
        for i in range(n):
            x = step / 2 + i * step + (step / 2 if offset and j % 2 else 0)
            y = step / 2 + j * step
            if x > SIDE:
                continue
            if kind == "radial":
                k = 1 - math.hypot(x - fx, y - fy) / (far * 0.6)
            elif kind == "waves":
                k = 0.5 + 0.5 * math.sin(freq * 2 * math.pi * math.hypot(x - fx, y - fy) / SIDE)
            else:
                k = ((x - SIDE / 2) * math.cos(angle) + (y - SIDE / 2) * math.sin(angle)) / SIDE + 0.5
            k = min(max(k, 0.0), 1.0)
            if k < 0.06:
                continue
            strong = k > 0.4
            out.append(_circle(x, y, step * 0.47 * k, fill=_c(main) if strong else _c(second, 40)))
    return out


def flow(rnd: random.Random, main: str, second: str) -> list[str]:
    """Лініі плыні: кожная — сума 2–3 сінусоід з выпадковымі частотамі; рытм таўшчынь."""
    rows = rnd.randint(7, 16)
    waves = [(SIDE * rnd.uniform(0.01, 0.05), rnd.uniform(0.6, 3.2), rnd.uniform(0, 6.3), rnd.uniform(-0.6, 0.6))
             for _ in range(rnd.randint(2, 3))]
    every = rnd.randint(2, 4)
    out = []
    for r in range(rows):
        y0 = SIDE * (r + 0.5) / rows
        pts = []
        for s in range(41):
            x = SIDE * s / 40
            y = y0 + sum(a * math.sin(2 * math.pi * f * x / SIDE + p + d * r) for a, f, p, d in waves)
            pts.append((x, min(max(y, 0.0), SIDE)))
        accent = r % every == 0
        out.append(_path(pts, f"{_pt(rnd.uniform(0.8, 1.4) if accent else rnd.uniform(0.3, 0.6))} + "
                              f"{_c(main) if accent else _c(second, 35)}"))
    return out


def truchet(rnd: random.Random, main: str, second: str) -> list[str]:
    """Пліткі Трушэ: у кожнай клетцы дзве чвэрці кола, паварот — выпадковы."""
    n = rnd.randint(5, 10)
    s = SIDE / n
    bias = rnd.uniform(0.25, 0.75)
    accent_share = rnd.uniform(0.1, 0.35)
    out = []
    for j in range(n):
        for i in range(n):
            x, y = i * s, j * s
            flip = rnd.random() < bias
            corners = ((x, y), (x + s, y + s)) if flip else ((x + s, y), (x, y + s))
            for cx, cy in corners:
                sx = 1 if cx == x else -1
                sy = 1 if cy == y else -1
                pts = [(cx + sx * s / 2 * math.cos(a), cy + sy * s / 2 * math.sin(a))
                       for a in (math.pi / 2 * t / 8 for t in range(9))]
                accent = rnd.random() < accent_share
                out.append(_path(pts, f"{_pt(1.1 if accent else 0.5)} + {_c(main) if accent else _c(second, 30)}"))
    return out


def rays(rnd: random.Random, main: str, second: str) -> list[str]:
    """Праменні з цэнтра або з краю; даўжыня і таўшчыня — рытмам."""
    cx, cy = rnd.choice(((0.5, 0.5), (0.5, 1.0), (0.0, 1.0), (0.5, 0.0), (rnd.uniform(0.3, 0.7), 0.6)))
    cx, cy = cx * SIDE, cy * SIDE
    n = rnd.randint(24, 72)
    span = 2 * math.pi if (cx, cy) == (SIDE / 2, SIDE / 2) else math.pi
    start = -math.pi if cy >= SIDE / 2 else 0.0
    inner = SIDE * rnd.uniform(0.04, 0.15)
    every = rnd.randint(3, 6)
    out = []
    for k in range(n):
        a = start + span * (k + 0.5) / n
        length = SIDE * (0.25 + 0.25 * rnd.random()) if k % every else SIDE * 0.5
        x1, y1 = cx + inner * math.cos(a), cy + inner * math.sin(a)
        x2, y2 = cx + length * math.cos(a), cy + length * math.sin(a)
        # абрэзаць па квадраце
        t = 1.0
        for v, d in ((x2, x2 - x1), (y2, y2 - y1)):
            if v < 0:
                t = min(t, (0 - (v - d)) / d if d else t)
            elif v > SIDE:
                t = min(t, (SIDE - (v - d)) / d if d else t)
        x2, y2 = x1 + (x2 - x1) * t, y1 + (y2 - y1) * t
        if not (_inside(x1, y1) and _inside(x2, y2)):
            continue
        accent = k % every == 0
        out.append(_line(x1, y1, x2, y2, f"{_pt(1.1 if accent else 0.4)} + {_c(main) if accent else _c(second, 35)}"))
    if rnd.random() < 0.7 and _inside(cx, cy) and 0 < cx < SIDE and 0 < cy < SIDE:
        out.append(_circle(cx, cy, inner * 0.7, fill=_c(main)))
    return out


def bars(rnd: random.Random, main: str, second: str) -> list[str]:
    """Рытм палос (вертыкальных або гарызантальных): шырыні і прамежкі — з seed."""
    vertical = rnd.random() < 0.5
    x = 0.0
    out = []
    while x < SIDE:
        w = SIDE * rnd.choice((0.012, 0.02, 0.035, 0.06, 0.1))
        gap = SIDE * rnd.choice((0.015, 0.03, 0.05))
        w = min(w, SIDE - x)
        length = SIDE * rnd.uniform(0.45, 1.0)
        start = (SIDE - length) * rnd.choice((0.0, 0.5, 1.0))
        fill = _c(main) if rnd.random() < 0.35 else _c(second, rnd.choice((20, 45, 65)))
        out.append(_rect(x, start, w, length, fill) if vertical else _rect(start, x, length, w, fill))
        x += w + gap
    return out


STYLES = {"orbits": orbits, "field": field, "halftone": halftone, "flow": flow, "truchet": truchet,
          "rays": rays, "bars": bars}


def problems(spec) -> list[str]:
    """Памылкі «cover.ornament»."""
    if not isinstance(spec, dict) or set(spec) - {"seed", "style"}:
        return ["«cover.ornament» — {\"seed\": N} і, па жаданні, \"style\""]
    out = []
    seed = spec.get("seed", 0)
    if not isinstance(seed, int) or isinstance(seed, bool) or not 0 <= seed <= MAX_SEED:
        out.append(f"«cover.ornament.seed» — цэлы лік 0…{MAX_SEED}")
    if spec.get("style") is not None and spec["style"] not in STYLES:
        out.append(f"«cover.ornament.style»: адзін з {', '.join(STYLES)}")
    return out


def pick(key: str, spec: dict) -> tuple[str, random.Random]:
    """Стыль і генератар для кнігі (key) і варыянта (seed)."""
    seed = int(spec.get("seed", 0))
    digest = hashlib.sha256(f"{key}\n{seed}".encode()).digest()
    rnd = random.Random(int.from_bytes(digest[:8], "big"))
    style = spec.get("style") or rnd.choice(sorted(STYLES))
    return style, rnd


def markup(key: str, spec: dict, main: str, second: str) -> str:
    """Выраз Typst (без «#»): квадрат з узорам па цэнтры месца для выявы."""
    style, rnd = pick(key, spec)
    shapes = "\n".join(STYLES[style](rnd, main, second))
    return f"align(center + horizon, box(width: {_mm(SIDE)}, height: {_mm(SIDE)}, clip: true)[\n{shapes}\n])"
