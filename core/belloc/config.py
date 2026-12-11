"""Канфіг гульні: games/<гульня>/game.json + лакальнае local/<гульня>/.

У рэпазіторыі (games/<гульня>/) — толькі наша:

    game.json        канфіг (поля — ніжэй і ў docstring рухавіка)
    translation/     пераклад: key, src_hash, bel, note (гл. tables.py)
    glossary.json    назвы
    lint_allow.txt   белы спіс лінтэра (дадаецца да агульнага)

Лакальна (local/<гульня>/, у .gitignore; іншае месца — зменная BELLOC_LOCAL):

    local.json       налады гэтай машыны: {"game_dir": "…"} і перавызначэнні
                     секцый game.json (напр. ключы рухавіка: {"unreal": {"aes_key": …}})
    source/          выцягнутае з гульні: <мова>.json, context.json, meta.json
    glossary.local.json  лакальны слой гласарыя — запісы з цытатамі тэксту гульні (glossary.py)
    build/           прамежкавыя вынікі
    work/            файлы пачак для агентаў

game.json:

    {"name": "Silver Pines", "engine": "unity-localization", "steam_appid": 0,
     "source_lang": "en", "fallback_lang": "de", "hint_lang": "ru",
     "<секцыя рухавіка>": {…}}

fallback_lang — другая крыніца **па радку**, калі арыгінала source_lang няма
(гібрыд: BATTLETECH — англійская дзе знойдзеная, нямецкая дзе не).
last_resort — крыніца для радкоў, дзе няма ні арыгінала, ні fallback (звычайна
"ru"); такія радкі пазначаюцца ў note як «крыніца: …» і ідуць на вычытку.

Каталог гульні: game_dir з local.json, інакш — бібліятэкі Steam па steam_appid.

Гульня, якую яшчэ не выкладваем, жыве ў local/private/games/<гульня>/ (свой прыватны
git, па-за гэтым рэпазіторыем) — тая ж структура, што ў games/; да рэліза яе папка
пераносіцца ў games/ звычайным камітам.

Віды праектаў (Kind): гульні (games/, game.json) і кнігі (books/, book.json,
лакальнае — local/books/<кніга>/). Шлях гульняў не мяняецца.
"""
from __future__ import annotations

import json
import os
from dataclasses import dataclass, field
from functools import cached_property

from . import steam
from .install.paths import inside

PKG = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(PKG))
GAMES = os.path.join(ROOT, "games")


def local_root() -> str:
    return os.environ.get("BELLOC_LOCAL") or os.path.join(ROOT, "local")


@dataclass(frozen=True)
class Kind:
    """Від праекта: дзе ён ляжыць у рэпазіторыі і як называецца яго канфіг.

    Гульні — games/<id>/game.json, лакальнае — local/<id>/ (як было заўсёды).
    Кнігі — books/<id>/book.json, лакальнае — local/books/<id>/: асобная папка,
    каб id кнігі не сутыкаўся з id гульні. Прыватныя праекты (яшчэ не
    выкладзеныя) — local/private/<від>/<id>/ з той жа структурай.
    """
    name: str           # папка ў рэпазіторыі: "games"
    config: str         # канфіг у папцы праекта: "game.json"
    noun: str           # для паведамленняў: "гульня"
    local_sub: str = "" # падпапка ў local/: "" для гульняў
    usage: str = ""     # як выклікаць каманды гэтага віду, для падказкі

    @property
    def repo(self) -> str:
        return os.path.join(ROOT, self.name)

    def roots(self) -> list[str]:
        """Дзе шукаць праекты па імені: папка рэпазіторыя, потым прыватная local/private/<від>/."""
        return [self.repo, os.path.join(local_root(), "private", self.name)]

    def local(self, pid: str) -> str:
        return os.path.join(local_root(), self.local_sub, pid)

    def known(self) -> list[str]:
        return sorted({n for r in self.roots() if os.path.isdir(r) for n in os.listdir(r)
                       if os.path.isfile(os.path.join(r, n, self.config))})

    def resolve(self, name_or_path: str) -> str:
        """Імя праекта → яго папка; папка з канфігам гэтага віду — як ёсць."""
        found = None
        if os.path.isfile(os.path.join(name_or_path, self.config)):
            found = os.path.abspath(name_or_path)
        else:
            for root in self.roots():
                cand = os.path.join(root, name_or_path)
                if os.path.isfile(os.path.join(cand, self.config)):
                    found = os.path.abspath(cand)
                    break
        if found is None:
            hint = "".join(f"; «{name_or_path}» — {k.noun}: {k.usage}" for k in KINDS.values()
                           if k is not self and name_or_path in k.known())
            raise SystemExit(f"{self.noun} «{name_or_path}» не знойдзена; ёсць: "
                             f"{', '.join(self.known()) or '—'}{hint}")
        pid = os.path.basename(found)
        if not self.local_sub and pid in reserved_local():
            raise SystemExit(f"{self.noun} «{pid}»: імя занятае папкай local/{pid}/ — "
                             f"перайменуйце папку праекта")
        return found


GAME = Kind("games", "game.json", "гульня", usage="python -m belloc <каманда> <гульня>")
BOOK = Kind("books", "book.json", "кніга", local_sub="books", usage="python -m belloc book <дзеянне> <кніга>")
KINDS = {k.name: k for k in (GAME, BOOK)}


def reserved_local() -> set[str]:
    """Падпапкі local/, што не належаць праектам: праект з такім id у local/<id>/ (гульня)
    сутыкнуўся б з імі. keys/ — catalog.py, dicts/ — dicts.py."""
    return {"private", "keys", "dicts"} | {k.local_sub for k in KINDS.values() if k.local_sub}


def kind_of(path: str) -> Kind | None:
    """Від праекта ў папцы — па файле канфігу; None, калі канфігу няма ці іх некалькі."""
    found = [k for k in KINDS.values() if os.path.isfile(os.path.join(path, k.config))]
    return found[0] if len(found) == 1 else None


def game_roots() -> list[str]:
    """Дзе шукаць гульні па імені: games/ рэпазіторыя, потым прыватныя local/private/games/."""
    return GAME.roots()


def known_games() -> list[str]:
    return GAME.known()


@dataclass
class Loc:
    id: str                           # імя папкі: silver-pines
    dir: str                          # games/<id>
    local: str                        # local/<id>
    name: str
    engine: str
    source_lang: str = "en"           # з чаго перакладаем
    fallback_lang: str | None = None  # другая крыніца па радку (гібрыд, гл. tables.py)
    last_resort: str | None = None    # крыніца для радкоў без арыгінала і fallback (RU, са сцягам)
    hint_lang: str | None = "ru"      # падказка (можа не быць)
    steam_appid: int | None = None
    raw: dict = field(default_factory=dict)
    local_raw: dict = field(default_factory=dict)

    # --- рэпазіторый: games/<id>/
    def path(self, *parts: str) -> str:
        """Файл у games/<id>/; шлях з game.json па-за ёй (`../…`) — памылка: PR з такім
        шляхам інакш чытаў бы файлы машыны мейнтейнера (і нёс бы іх у рэліз)."""
        return inside(self.dir, *parts)

    @property
    def translation(self) -> str:
        return self.path("translation")

    @property
    def glossary(self) -> str:
        return self.path(self.raw.get("glossary", "glossary.json"))

    @property
    def glossaries(self) -> list[str]:
        """Слаі гласарыя, што ёсць: публічны і лакальны (glossary.py)."""
        files = [self.glossary, self.local_path("glossary.local.json")]
        return [f for f in files if os.path.exists(f)]

    @property
    def lint_allow(self) -> list[str]:
        files = [os.path.join(PKG, "lint", "allow_common.txt"),
                 self.path(self.raw.get("lint_allow", "lint_allow.txt"))]
        return [f for f in files if os.path.exists(f)]

    # --- лакальна: local/<id>/
    def local_path(self, *parts: str) -> str:
        return os.path.join(self.local, *parts)

    @property
    def source(self) -> str:
        return self.local_path("source")

    @property
    def build(self) -> str:
        return self.local_path("build")

    @property
    def work(self) -> str:
        return self.local_path("work")

    # --- гульня
    @cached_property
    def game_dir(self) -> str:
        d = self.local_raw.get("game_dir")
        if d:
            return d
        if self.steam_appid:
            found, _ = steam.find_game(self.steam_appid)
            if found:
                return found
        raise SystemExit(
            f"{self.id}: гульня не знойдзена ў Steam — пакладзіце шлях у "
            f"{self.local_path('local.json')}: {{\"game_dir\": \"…\"}}")

    def game(self, *parts: str) -> str:
        return os.path.join(self.game_dir, *parts)

    def steam_buildid(self) -> str | None:
        return steam.buildid(self.game_dir, self.steam_appid)

    def section(self, name: str) -> dict:
        """Секцыя рухавіка (напр. "unity") з game.json, перавызначаная local.json."""
        if name not in self.raw and name not in self.local_raw:
            raise SystemExit(f"{self.id}: у game.json няма секцыі «{name}»")
        return {**self.raw.get(name, {}), **self.local_raw.get(name, {})}


def resolve(name_or_path: str) -> str:
    """'silver-pines' → games/silver-pines (або local/private/games/…); папка з game.json — як ёсць."""
    return GAME.resolve(name_or_path)


def _json(path: str) -> dict:
    if not os.path.exists(path):
        return {}
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def load(name_or_path: str) -> Loc:
    d = resolve(name_or_path)
    gid = os.path.basename(d)
    raw = _json(os.path.join(d, GAME.config))
    local = GAME.local(gid)
    return Loc(id=gid, dir=d, local=local, name=raw["name"], engine=raw["engine"],
               source_lang=raw.get("source_lang", "en"),
               fallback_lang=raw.get("fallback_lang") or None,
               last_resort=raw.get("last_resort") or None,
               hint_lang=raw.get("hint_lang", "ru"),
               steam_appid=raw.get("steam_appid"), raw=raw,
               local_raw=_json(os.path.join(local, "local.json")))
