# SPDX-License-Identifier: GPL-3.0-or-later
"""Замацаваная Windows-зборка retoc для працы з Unreal IoStore."""

import hashlib
import io
import os
from pathlib import Path
import subprocess
import sys
import tempfile
from urllib.request import urlopen
from zipfile import ZipFile

from .config import local_root
from .install.target import sha256

FILE = "retoc.exe"
ARCHIVE = "retoc_cli-x86_64-pc-windows-msvc.zip"
VERSION = "0.1.5"
URL = f"https://github.com/trumank/retoc/releases/download/v{VERSION}/{ARCHIVE}"
ARCHIVE_SHA256 = "cc036b06ad3bdcf7003690b00d82719980c374e48a95bf0654f9959148d263aa"
EXE_SHA256 = "a145f3557ec60b163ed1b78b2f380232d2753fa30350c8013c98e171db3ae7e7"
LICENSE = Path(__file__).resolve().parent / "engines/unreal_iostore/RETOC-LICENSE.txt"


def tool_path():
    if getattr(sys, "frozen", False):
        return Path(sys._MEIPASS, "tools", FILE)
    return Path(local_root(), "tools", FILE).resolve()


def executable():
    if sys.platform != "win32":
        raise ValueError("Гэты пераклад пакуль збіраецца толькі на Windows.")
    tool = tool_path()
    if tool.is_file() and sha256(str(tool)) == EXE_SHA256:
        return tool
    if getattr(sys, "frozen", False):
        raise ValueError(f"Няма файла {FILE}, або ён зменены: яго мог выдаліць антывірус. "
                         "Спампуйце лаўнчар або ўсталёўшчык нанова.")
    raise ValueError(f"Патрэбны правераны retoc {VERSION}. "
                     "У зыходніках belloc запусціце python -m belloc.retoc.")


def bundle_args():
    try:
        tool = executable()
    except ValueError as exc:
        raise SystemExit(str(exc)) from exc
    # ZIP з retoc нясе самадастатковы exe. PyInstaller мусіць пакінуць яго байты.
    return ["--add-data", f"{tool}{os.pathsep}tools",
            "--add-data", f"{LICENSE}{os.pathsep}tools"]


def command(tool, *args):
    try:
        result = subprocess.run(
            [str(tool), *map(str, args)], cwd=tool.parent, capture_output=True, timeout=60,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
    except subprocess.SubprocessError as exc:
        raise ValueError(f"Памылка retoc ({args[0]})") from exc
    if result.returncode:
        error = result.stderr.decode("utf-8", "replace").strip()[:600]
        raise ValueError(f"retoc ({args[0]}): {error or result.returncode}")
    return result.stdout


def setup():
    """Спампаваць інструмент для распрацоўкі і зборкі лаўнчара."""
    if os.name != "nt" or getattr(sys, "frozen", False):
        raise SystemExit("Гэта каманда для зыходнікаў belloc на Windows x64.")
    tool = tool_path()
    if tool.is_file() and sha256(str(tool)) == EXE_SHA256:
        return tool
    with urlopen(URL, timeout=30) as response:
        data = response.read(4 << 20)
    if hashlib.sha256(data).hexdigest() != ARCHIVE_SHA256:
        raise SystemExit("Не супала кантрольная сума архіва retoc.")
    with ZipFile(io.BytesIO(data)) as archive:
        exe = archive.read(FILE)
    if hashlib.sha256(exe).hexdigest() != EXE_SHA256:
        raise SystemExit("Не супала кантрольная сума retoc.exe.")
    tool.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=tool.parent, suffix=".tmp", delete=False) as staged:
        staged.write(exe)
    try:
        os.replace(staged.name, tool)
    finally:
        Path(staged.name).unlink(missing_ok=True)
    return tool


if __name__ == "__main__":
    print(setup())
