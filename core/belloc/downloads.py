"""Сутачная статыстыка GitHub Releases. Зборка з кораня рэпазіторыя без залежнасцей."""
from __future__ import annotations

import datetime as dt
import json
from pathlib import Path
import re
import sys

from .install import external, paths

VERSION = re.compile(r"[0-9]+(?:\.[0-9]+){0,3}")


def today() -> str:
    return dt.datetime.now(dt.UTC).date().isoformat()


def parse(data: bytes) -> dict:
    """У статыстыцы прымаем толькі дату і лічыльнікі. Усталёўка ад іх не залежыць."""
    stats = json.loads(data)
    if not isinstance(stats, dict) or type(stats.get("schema")) is not int or stats["schema"] != 1:
        raise ValueError("Невядомы фармат статыстыкі")
    date = stats.get("date")
    if not isinstance(date, str) or dt.date.fromisoformat(date).isoformat() != date or date > today():
        raise ValueError("Няправільная дата статыстыкі")
    games = stats.get("games")
    if not isinstance(games, dict) or not games:
        raise ValueError("Няма статыстыкі")
    for gid, counts in games.items():
        if not paths.GAME_ID.fullmatch(gid) or ".." in gid or not isinstance(counts, dict) or not counts:
            raise ValueError("Няправільны запіс статыстыкі")
        for version, count in counts.items():
            if len(version) > 32 or not VERSION.fullmatch(version) or type(count) is not int or not 0 <= count < 2**63:
                raise ValueError("Няправільны лічыльнік")
    return {"schema": 1, "date": date, "games": games}


def count_files(release: dict, expected: set[str]) -> int:
    """Не ўлічваем зыходнікі, подпісы, кантрольныя сумы і іншыя ўкладанні."""
    found = {}
    for asset in release["assets"]:
        name = asset["name"]
        if name in expected:
            count = asset["download_count"]
            if asset["state"] != "uploaded" or type(count) is not int or count < 0:
                raise ValueError(f"Файл яшчэ не гатовы або няма лічыльніка: {name}")
            found[name] = count
    if found.keys() != expected:
        raise ValueError(f"Няпоўны рэліз {release['tag_name']}: {sorted(expected - found.keys())}")
    return sum(found.values())


def collect(pages: list, legacy: dict, games: dict, installers: dict) -> dict:
    counts = {gid: {} for gid in games}
    for page in pages:
        for release in page:
            if release["draft"] or release["prerelease"]:
                continue
            gid, sep, version = release["tag_name"].rpartition("-v")
            if not sep or gid not in games or not VERSION.fullmatch(version):
                continue
            names = {f"{gid}-{version}.zip", f"{installers[gid]}_{version}.zip"}
            counts[gid][version] = count_files(release, names)

    # Першы выпуск Silver Pines быў да belloc. Пры пераносе рэліза не лічыць яго двойчы.
    if "silver-pines" in counts and "1.0" not in counts["silver-pines"]:
        if legacy["tag_name"] != "v1.0" or legacy["draft"] or legacy["prerelease"]:
            raise ValueError("Няма выпуску Silver Pines 1.0")
        counts["silver-pines"]["1.0"] = count_files(legacy, {"SilverPines_BE_1.0.zip", "SilverPines_BE_1.0_files.zip"})

    for gid, entry in games.items():
        if entry["version"] not in counts[gid]:
            raise ValueError(f"Няма рэліза для бягучай версіі {gid}")
    return {"schema": 1, "date": today(), "games": counts}


def main(releases: str, legacy: str, output: str):
    def read(path):
        return json.loads(Path(path).read_bytes())

    # Знешнія моды спампоўваюцца з рэлізаў аўтараў, у belloc для іх няма game.json.
    games = {gid: entry for gid, entry in read("catalog/catalog.json")["games"].items()
             if entry.get("engine") != external.NAME}
    installers = {gid: read(paths.inside("games", paths.game_id(gid), "game.json"))["release"]["file"]
                  for gid in games}
    stats = collect(read(releases), read(legacy), games, installers)
    data = json.dumps(stats, ensure_ascii=False, sort_keys=True, indent=1) + "\n"
    parse(data.encode("utf-8"))
    Path(output).write_text(data, encoding="utf-8", newline="\n")
    print(f"Гульняў: {len(games)}, спампоўванняў: {sum(sum(c.values()) for c in stats['games'].values())}")


if __name__ == "__main__":
    main(*sys.argv[1:])
