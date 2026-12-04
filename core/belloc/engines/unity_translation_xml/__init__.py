"""Табліцы перакладу Mobius у TextAsset (Outer Wilds, Unity 2019, Mono) — фармат у table.py.

Мовы — фіксаваны enum з 12 слотаў (TextTranslation.Language); слот грузіць
`Resources/Translation/<папка>/Translation` (ENG SPA GER FRE ITA POL POR JPN RUS ZHO
KOR TUR), назвы моў у меню — радкі ў Assembly-CSharp.dll. Новай мовы без змены кода
не дадаць, таму беларуская займае слот мовы target: яе табліца ў resources.assets
перапісваецца табліцай арыгінала з нашым тэкстам (дзе перакладу няма — англійскі).

Секцыя "translation_xml" у game.json:
  data_dir   "OuterWilds_Data"
  langs      {"en": "ENG", "ru": "RUS"}      — мовы для extract: код → папка ў Resources
  target     "TUR"                           — слот, які займае беларуская
  fonts      {"files": ["level0", …],        — сцэны з MonoBehaviour TextTranslation
              "slot": 11,                    — нумар слота target у масівах шрыфтоў
              "set": {"m_gameOverFonts": "…"}}  — поле → імя Font (у тым жа файле, што
                                               і шрыфт слота): статычны атлас без І/Ў
                                               замяняецца дынамічным TTF

**Ключ радка — хэш** (table.key_hash): у табліцы гульні ключ — англійскі тэкст. У
секцыі ui ключ — лік. Табліцы CSV і кантэкст — па сыходных XML гульні (sources.py):
dialogue/<размова>, nomai/<месца>, shiplog/<планета>, misc, ui.

Вынік extract (local/<гульня>/source/):
  <мова>.json   {табліца: {ключ: тэкст}}
  context.json  {табліца: {ключ: хто гаворыць, вузел, блок номаі, запіс журнала}}
  meta.json     версія Unity, buildid Steam, колькасці

apply мяняе resources.assets (табліца слота target) і сцэны fonts.files (PPtr шрыфтоў
на месцы, памер файла той жа).
"""
from .common import NAME, SECTION  # noqa: F401
from .extract import extract  # noqa: F401
from .apply import payload, check_path, apply, restore, installed  # noqa: F401

from ..unity import PYINSTALLER as _UNITY  # noqa: E402
PYINSTALLER = [*_UNITY, "--exclude-module", "cv2", "--exclude-module", "spylls"]
