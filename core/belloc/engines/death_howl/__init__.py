# SPDX-License-Identifier: GPL-3.0-or-later
"""Death Howl. Unity 2022.3.62f2, Mono, Windows, Steam 22568280.

Пяць файлаў Unity і бібліятэка гульца. Дапаможная праграма пастаўляецца
ў складзе belloc. Пакет перакладу змяшчае тэксты і вольны шрыфт.
"""

import base64
import hashlib
import json
import os
from pathlib import Path

from ... import tables, twag_tools
from ...payload import asset
from ..northlight import writes
from ..unity.fixed import ERRORS, VERIFY, FixedBuild
from . import assets, strings
from .assets import require

NAME = "unity-death-howl"
SECTION = "death_howl"
WINDOWS_ONLY = True
PYINSTALLER = [arg for m in ("UnityPy", "cv2", "spylls", "fontTools", "numpy", "PIL")
               for arg in ("--exclude-module", m)]
DATA = "Death Howl_Data"
DLL = "Managed/Assembly-CSharp.dll"
FONT = "fonts/VohlasBE-Regular.ttf"
FONT_HASH = "afdd976995198cc3e07c03becb55559125afea62ea959d25cac27f6966fa67a6"
ORIGINAL = {
    "resources.assets": "c9ddf2b58726204f904978024d4f6b2e9b282bcd451656b98c08553381f892ee",
    "level1": "d2c4721437485ad50ee332d9b3632db898407fd5441dd860deb2663f3e3d7ee0",
    "level3": "bcf376603759062ec7c6a4e32fc808219b9fcfc777b78470615a58e32e3f2527",
    "sharedassets1.assets": "0cae0ad1be77fab4e7a52b655bbaf8813ea7915dd2842bfc7d7d5ce6e424c5a8",
    "sharedassets3.assets": "738c8683a2d17e07c6c800f4f384894590e8d3d60195d2ed30ec953ef62877d7",
    DLL: "99819c97d5e7f2beebaf6c3ff0b17b9d067686b374989953c7668da4670b48f8",
}
STANDALONE = {
    "resources.assets": "d16837060ce53544efe871da24c4bea2ec7f619f57bd8ab230209b935998caf3",
    "level1": "158dee1ea0f25e1ce4c245bf9cfda56f547f07baa8f926fff37d965d5b172b13",
    "level3": "55985be9a269332af0f82bfecdb9bea7bb5876ade6593a70de80bb47bcc35f48",
    "sharedassets1.assets": "a79ff2cc98d6f5eb4125aecf1a2aec5423197fb20c1504a70dd451080b466983",
    "sharedassets3.assets": "c198b2d0ad3e1dd82a73d58587c06f5b9aa1d9cf3259f2a220b693d3bcaf84ac",
    DLL: "8ff78e869eab1be92cdb29fa0e8efd866dc38eb570f52aafe1e873c7f2b2bfd8",
}
SWITCH = (
    "Знойдзены асобны беларусізатар Death Howl 1.0. Аперацыя спынена.\n"
    "Закрыйце гульню. У яе папцы запусціце _DeathHowl_BE\\unins000.exe і выдаліце "
    "асобны пераклад. Захавайце папку _DeathHowl_BE да завяршэння выдалення.\n"
    "Пры ручной усталёўцы вярніце арыгіналы або праверце цэласнасць файлаў у Steam. "
    "Потым усталюйце пераклад праз belloc."
)


def check_path(p):
    return os.path.join(DATA, "resources.assets")


def _read(path, digest):
    data = path.read_bytes()
    require(hashlib.sha256(data).hexdigest() == digest, f"зменены файл {path.name}")
    return data


def _literals(folder, helper, source):
    original = folder / "original.dll"
    original.write_bytes(_read(source, ORIGINAL[DLL]))
    dump = folder / "strings.tsv"
    twag_tools._run([helper, original, dump], folder)
    result = {}
    for line in dump.read_text("utf-8-sig").splitlines():
        key, value = line.split("\t")
        s = base64.b64decode(value, validate=True).decode().replace("\r", "")
        require(result.setdefault(int(key), s) == s, "розныя фрагменты ў адным метадзе")
    require(set(result) == set(range(36, 90)), "няпоўны набор фрагментаў")
    return result


def _load(sources, folder, helper):
    objects = {k: assets.Assets(_read(sources[k], ORIGINAL[k]), meta) for k, meta in assets.META.items()}
    keys = [*assets.UI, *assets.LANGUAGE, assets.DICTIONARY, assets.FONT, assets.PANEL]
    raw = {(k, i): objects[k].get(i) for k, i in keys}
    rows = assets.dictionary(raw[assets.DICTIONARY])
    main = {i: r["translations"][0].replace("\r", "") for i, r in enumerate(rows[1:], 1)}
    require(len(set(main.values())) == len(main), "паўторны ключ пошуку")
    extra = {i: assets.text(raw[k]).replace("\r", "") for i, k in enumerate(assets.UI, 1)}
    extra.update(_literals(folder, helper, sources[DLL]))
    return objects, raw, rows, main, extra


def extract(loc, out=None):
    try:
        files = BUILD.targets(loc.game_dir)
        require(not writes.unfinished(files), "спачатку завяршыце ўсталёўку або выдаленне")
        sources = BUILD.sources(files)
        with twag_tools.tool(death_howl=True) as (folder, helper):
            _, _, rows, main, extra = _load(sources, folder, helper)
        en = strings.units(main, extra)
        ru = {table: {k: rows[int(k)]["translations"][5] for k in en[table]}
              for table in ("dictionary", "short")}
        meta = {"steam_buildid": loc.steam_buildid(), "source": "game"}
        dest = Path(out or loc.source)
        dest.mkdir(parents=True, exist_ok=True)
        for name, data in (("en", en), ("ru", ru), ("meta", meta)):
            with (dest / f"{name}.json").open("w", encoding="utf-8", newline="\n") as f:
                json.dump(data, f, ensure_ascii=False, indent=1)
    except ERRORS as exc:
        raise SystemExit(f"Death Howl: {exc}. {VERIFY}") from exc


def payload(loc):
    hashes = {t: {r["key"]: r["src_hash"] for r in rows if r["bel"]}
              for t, rows in tables.load_repo(loc).items()}
    return {SECTION: {}, "src_hash": hashes, "assets": [FONT, "fonts/OFL.txt"]}


def _stage(sources, p, tmp):
    font = _read(Path(asset(p, FONT)), FONT_HASH)
    with twag_tools.tool(death_howl=True) as (folder, helper):
        objects, raw, rows, main, extra = _load(sources, folder, helper)
        common, labels = strings.translate(rows, main, extra, p)
        delta = assets.changes(raw, rows, common, font)
        table = folder / "labels.tsv"

        def encoded(value):
            return base64.b64encode(value.encode("utf-8")).decode("ascii")

        with table.open("w", encoding="ascii", newline="\n") as f:
            for kind, mapping in labels.items():
                for old, new in mapping.items():
                    if kind == "panel" or old != new:
                        f.write(f"{kind}\t{encoded(old)}\t{encoded(new)}\n")
        output = tmp / Path(DLL).name
        check = folder / "check.tsv"
        twag_tools._run([helper, folder / "original.dll", check, table, output.resolve()], folder)
        require(check.read_bytes() == (folder / "strings.tsv").read_bytes(), "змяніліся фрагменты")
    for name, obj in objects.items():
        file = tmp / name
        file.write_bytes(obj.rewrite(delta[name]))
        obj.verify(file.read_bytes(), delta[name])
    return [str(tmp / Path(name).name) for name in sources], sum(map(len, p["strings"].values()))


def fonts_report(loc, chars=None):
    from io import BytesIO

    import UnityPy
    from fontTools.ttLib import TTFont

    from ...install.paths import inside

    path = Path(loc.dir, FONT)
    _read(path, FONT_HASH)
    with TTFont(path) as font:
        codes = font.getBestCmap()
    # Значкі належаць інтэрфейсу PixelHowl, а не шрыфту дыялогаў.
    path = Path(inside(loc.game_dir, DATA, "sharedassets0.assets"))
    env = UnityPy.load(path.read_bytes())
    obj = next((o for o in env.objects if o.path_id == 39 and o.type.name == "Font"), None)
    if not obj or obj.read().m_Name != "PixelHowl_v01":
        raise SystemExit("Не знойдзены PixelHowl")
    with TTFont(BytesIO(bytes(obj.read().m_FontData))) as pixel:
        interface = pixel.getBestCmap()
    icons = set("¢¤¦®©")
    letters = "АБВГДЕЁЖЗІЙКЛМНОПРСТУЎФХЦЧШЫЬЭЮЯ"
    missing = {c for c in letters + letters.lower() if ord(c) not in codes or ord(c) not in interface}
    missing.update(c for c in icons if ord(c) not in interface)
    missing.update(chr(c) for c in chars or () if c not in codes and chr(c) not in icons
                   and not chr(c).isspace())
    print(f"Vohlas BE — {len(codes)} знакаў, PixelHowl — {len(interface)}. Правераны беларускі алфавіт і значкі.")
    if missing:
        raise SystemExit("Няма знакаў " + "".join(sorted(missing)))


BUILD = FixedBuild("Death Howl", 22568280, DATA, ORIGINAL, STANDALONE, SWITCH,
                   "ў наладах мову «Беларуская»", _stage)
apply = BUILD.apply
installed = BUILD.installed
restore = BUILD.restore
