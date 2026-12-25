# SPDX-License-Identifier: GPL-3.0-or-later
"""Northlight: COTR v2/v3 і пары .bin/.rmdp.

Секцыя northlight:
  dir               data_pack2/pc — шлях адносна каталога гульні
  target            ru — моўны слот, які замяняецца
  source            en — крыніца для праверкі адбіткаў арыгінала
  keep_source_keys  ключы, для якіх патрэбны арыгінальны EN замест RU
  districts        застаўкі раёнаў (неабавязкова). blob — імя малога
                   base-generic-*.rmdblob у data_pack2/pc. ui_sha256 — SHA-256
                   арыгінальнага ui.ui. zones — назвы zone_*, для якіх
                   у пакеце ёсць districts/zone_*_be.svg.

Патрэбныя пары base-en і base-ru: .rmdtoc + -000.rmdblob.
extract абмяжоўвае табліцы ключамі рускага слота; арыгіналы піша толькі ў local/.
apply замяняе радкі па ключах толькі пры супадзенні src_hash з бягучым EN.
EULA_TEXT і keep_source_keys бяруцца з гульні пры ўсталёўцы, не з пакета.
Target захоўвае арыгіналы як .orig і хэшы выніку як .bel.
Паўторная ўсталёўка выкарыстоўвае сапраўдныя арыгіналы; Steam можа абнавіць іх.
Звычайны збой запісу адкочваецца для ўсіх файлаў перакладу і іх метак.
У профілях schema 6 і 7 файлы падмяняюцца цалкам, а пасля абрыву (адключэнне святла,
зняты працэс) наступны запуск разбірае іх па журнале `.bel-journal` (writes.py).
Застаўкі ставяцца пры супадзенні ui_sha256. Пакет з імі патрабуе payload schema 4.
Рэжым out піша ў іншую папку і не мяняе гульню.
Залежнасці модуля — толькі стандартная бібліятэка Python.
Alan Wake II: `format: "aw2"`, англійскі слот, асобны blob для заставак.
`ui_sha256` змяшчае адбіткі main, menu і computer. Пакет патрабуе schema 6.

Профілі schema 7
  firebreak  COTR v2, en → ru. `ui_sha256` уключае сем SVG у mission_titles/.
             `keep_source_keys` бярэ выбраныя значэнні з табліцы EN гульні.
  control    .bin v9 і .rmdp, en → ru, уключаючы ключы толькі з EN.
  alan-wake  .bin v2 і .rmdp, англійскі слот, два растравыя шрыфты.
             `en_sha256` — пара адбіткаў арыгінала ў парадку .bin, .rmdp.
"""
from .adapter import NAME, SECTION, payload, check_path, extract, apply, restore, installed

# Усталёўшчык выкарыстоўвае толькі стандартную бібліятэку.
PYINSTALLER = [
    "--exclude-module", "UnityPy", "--exclude-module", "cv2", "--exclude-module", "spylls",
    "--exclude-module", "fontTools", "--exclude-module", "PIL", "--exclude-module", "numpy",
]
