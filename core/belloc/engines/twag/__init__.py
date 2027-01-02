# SPDX-License-Identifier: GPL-3.0-or-later
"""The Witcher Adventure Game. Steam 1202166 для Windows, слот Polish.

Усе чатыры файлы маюць фіксаваныя шляхі і правераныя арыгіналы.
Код і інструмент для .NET пастаўляюцца толькі разам з belloc.
"""

import json
import os
from pathlib import Path

from ... import tables, twag_tools
from ..unity.fixed import ERRORS, VERIFY, FixedBuild
from ..northlight import writes
from . import assets, fonts, strings

NAME = "unity-twag"
SECTION = "twag"
WINDOWS_ONLY = True
PYINSTALLER = [
    "--exclude-module",
    "UnityPy",
    "--exclude-module",
    "cv2",
    "--exclude-module",
    "spylls",
    "--exclude-module",
    "fontTools",
    "--exclude-module",
    "numpy",
]
DATA = "TheWitcherAdventureGame_Data"
DLL = "Managed/Assembly-CSharp.dll"
ORIGINAL = {
    assets.UI: "bfc384d5bc4cb816bfbcc800a116fb68307c71a0db5234fb0ddc1922b3627484",
    assets.DECK: "2d299f38eb08f3c2585195b90f7063572fcd3cb53d527146a20e7eedddba735e",
    assets.RES: "05ce7711eff8e38281a9deba7ddd8894fa4edd0c944bfe0c4bf8a62aa1b1da6f",
    DLL: twag_tools.ORIGINAL,
}
# Гэтыя два файлы дазваляюць пазнаць асобны пераклад 1.0 без метак belloc.
STANDALONE = {
    assets.UI: "677f1c10ed8b54f47b4f019ac968456c3c7609e03b63aff08145e771e76092d6",
    assets.DECK: "cf149eeef5d75723c99d1d54da949c67844886a2b1a302eb0e3ab5ba773c1adc",
}
SWITCH = (
    "Знойдзены файлы асобнага беларусізатара 1.0. Аперацыя спынена.\n"
    "Каб перайсці на belloc, выканайце наступныя крокі.\n"
    "1. Закрыйце гульню.\n"
    "2. У папцы гульні запусціце _TWAG_BE\\unins000.exe і выдаліце асобны пераклад.\n"
    "   Не выдаляйце ўручную папку _TWAG_BE. Калі файла няма, праверце цэласнасць файлаў у Steam.\n"
    "3. Зноў запусціце ўсталёўшчык belloc."
)


def check_path(p):
    return os.path.join(DATA, assets.UI)


def _build():
    return FixedBuild("TWAG", 1202166, DATA, ORIGINAL, STANDALONE, SWITCH,
                      "Options → Language → Беларуская", _stage)


def _targets(root):
    return _build().targets(root)


def _sources(files):
    return _build().sources(files)


def _objects(sources):
    return {k: assets.Unity(path.read_bytes()) for k, path in sources.items() if k != DLL}


def extract(loc, out=None):
    try:
        files = _targets(loc.game_dir)
        if writes.unfinished(files):
            raise ValueError("спачатку завяршыце ўсталёўку або выдаленне")
        index, _ = strings.collect(_objects(_sources(files)))
        folder = Path(out or loc.source)
        folder.mkdir(parents=True, exist_ok=True)
        for lang, col in (("en", 0), ("pl", 1), ("meta", None)):
            data = {}
            if col is None:
                data = {"steam_buildid": loc.steam_buildid(), "source": "game"}
            else:
                for (table, uid), row in index.items():
                    if row[col]:
                        data.setdefault(table, {})[uid] = row[col]
            with (folder / f"{lang}.json").open("w", encoding="utf-8", newline="\n") as f:
                json.dump(data, f, ensure_ascii=False, indent=1)
    except ERRORS as exc:
        raise SystemExit(f"TWAG: {exc}. {VERIFY}") from exc


def fonts_report(loc, chars=None):
    """Прачытаць сямёрку абноўленых шрыфтоў без запісу ў гульню."""
    objects = _objects(_sources(_targets(loc.game_dir)))
    additions = fonts.additions(objects, {"assets_root": loc.dir})
    for pid in fonts.LAYOUT:
        page = additions[assets.UI if pid == 1123 else assets.DECK][pid]
        name, pos = assets.string(page, 64)
        count = struct.unpack_from("<I", page, pos)[0]
        codes = {struct.unpack_from("<I", page, pos + 4 + i * 40)[0] for i in range(count)}
        missing = set(chars or ()) - codes
        print(f"{name.decode()}: {count}, бракуе {len(missing)}")
        if missing:
            raise SystemExit("Няма знакаў " + "".join(map(chr, sorted(missing))))


def payload(loc):
    hashes = {
        name: {r["key"]: r["src_hash"] for r in rows if r["bel"]}
        for name, rows in tables.load_repo(loc).items()
    }
    return {SECTION: {}, "src_hash": hashes, "assets": list(fonts.FILES)}


def _stage(sources, p, tmp):
    objects = _objects(sources)
    delta, count = strings.changes(objects, p)
    additions = fonts.additions(objects, p)
    fonts.check_places(additions, p["strings"]["places"])
    staged = []
    for name, source in sources.items():
        temp = tmp / Path(name).name
        if name == DLL:
            twag_tools.labels(source, temp)
        else:
            changed = objects.pop(name).rewrite(delta[name], additions.get(name))
            temp.write_bytes(changed.a)
            if temp.read_bytes() != changed.a:
                raise ValueError(f"не супала кантрольнае чытанне {name}")
            del changed
        staged.append(str(temp))
    return staged, count


def apply(game_dir, p, out=None, log=print):
    return _build().apply(game_dir, p, out, log)


def installed(game_dir, p):
    return _build().installed(game_dir, p)


def restore(game_dir, p, log=print):
    return _build().restore(game_dir, p, log)
