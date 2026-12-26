"""Лаўнчар — акно (PySide6): усе пераклады каталога адной сеткай і панэль выбранай гульні.

Уверсе — ўкладкі («Усе гульні» / «На камп’ютары» / «Абнаўленні»), пошук і абнаўленне спісу; пад імі —
паласа «ёсць абнаўленні — Абнавіць усё» і «ёсць новы лаўнчар». Пасярэдзіне — сетка карткаў
(вокладка, назва, стан; падчас усталёўкі — паласа прагрэсу), справа — панэль выбранай гульні:
што перакладзена, версія, хто пераклаў (credits з каталога), якую мову замяняе, кнопкі.
Унізе — выбар папкі гульні, журнал, радок стану і сувязь з камандай.

Пры ўключаным аўтаабнаўленні пастаўленыя пераклады абнаўляюцца самі (run_queue(auto=True)), а
лаўнчар у сталым месцы спампоўвае і правярае сваю новую версію (update.py) і прапануе
перазапуск; распакаваны абы-дзе — прапануе пераехаць.

Логіка — games.py (тая ж, што ў кансольным main.py); тут толькі інтэрфейс. Каталог і
сканаванне — у асобным патоку, усталёўка і выдаленне — у асобным працэсе (start_process).
Вокладкі — з лакальнага кэша Steam (steam.cover); калі гульні там няма — па адрасе cover з
каталога (CDN крамы Steam) у фоне, з уласным кэшам (catalog.fetch_cover). Іначай у сетку
лаўнчар ходзіць толькі па каталог, статыстыку спампоўванняў, пакеты перакладаў і свае абнаўленні.

    python launcher/app.py [--catalog <url|файл>]
"""
from __future__ import annotations

import argparse
import html
import multiprocessing
import os
import queue
import re
import sys
import time
import traceback
import zlib

from PySide6.QtCore import QEvent, QObject, QSize, Qt, QThread, QTimer, QUrl, Signal, Slot
from PySide6.QtGui import QAction, QDesktopServices, QIcon, QPainter, QPainterPath, QPixmap
from PySide6.QtWidgets import (QApplication, QBoxLayout, QButtonGroup, QDialog, QFileDialog, QFrame, QGridLayout,
                               QHBoxLayout, QLabel, QLineEdit, QMainWindow, QMenu, QMessageBox, QProgressBar,
                               QPushButton, QScrollArea, QSizePolicy, QSplitter, QTextBrowser, QVBoxLayout, QWidget)

from belloc import catalog, downloads, steam
from belloc.install import external

from appearance import STYLE, icon, switch_icon
import games
from journal import Event, Journal
import stub
import update

NAME = "belloc"                         # назва праграмы: шапка, загаловак акна, дыялогі
TITLE = "беларускія пераклады гульняў"
VERSION = games.VERSION                 # версія лаўнчара (у загалоўку акна; каталог: "launcher")
GRID_MARGIN = 19                        # да рамкі карткі; да вокладкі яшчэ 4 px
GAP = 8
SORTS = {"default": "Спачатку абнаўленні і свае гульні", "name": "Паводле назвы",
         "date": "Паводле даты абнаўлення ↓", "added": "Паводле даты дадання ↓",
         "popular": "Паводле папулярнасці"}
ICON = os.path.join(getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__))), "icon.ico")

ACTION_LABEL = {"install": "Усталяваць", "update": "Абнавіць да {v}", "reinstall": "Паставіць нанова"}
COVER_COLORS = ["#4a3b2a", "#2d4a3e", "#3b2d4a", "#4a2a2a", "#1f2f3f", "#4a3f22", "#2a3b4a", "#3f2a40"]
FILTERS = ("Усе гульні", "На камп’ютары", "Абнаўленні")


def plain(text: str = "", name: str | None = None, wrap: bool = False) -> QLabel:
    """Надпіс для тэксту з каталога: толькі звычайны тэкст — HTML з сеткі не разбіраецца."""
    lb = QLabel(str(text))
    lb.setTextFormat(Qt.PlainText)
    if name:
        lb.setObjectName(name)
    lb.setWordWrap(wrap)
    return lb


def cover_path(item: dict) -> str | None:
    """Файл вокладкі без сеткі: лакальны кэш Steam, потым спампаваная раней з каталога."""
    return (steam.cover(item["appid"]) if item["appid"] else None) \
        or catalog.cached_cover(item["id"], item["entry"].get("cover"))


def set_cover(cover: QLabel, item: dict, w: int):
    """Вокладка ў прапорцыях Steam (460×215). Пры змене шырыні бяром зыходны памер."""
    gid = item["id"]
    h = round(w * 215 / 460)
    cover.setFixedSize(w, h)
    cover.setAlignment(Qt.AlignLeft | Qt.AlignBottom)
    # Пры расцягванні акна не абыходзім папкі Steam для кожнага пікселя.
    if "cover_path" not in item:
        item["cover_path"] = cover_path(item)
    path = item["cover_path"]
    pix = QPixmap(path) if path else QPixmap()
    if not pix.isNull():
        # Стыль QLabel закругляе фон, але не выяву. У карткі ніжнія куты прамыя.
        tile = cover.objectName() == "cover"
        # Малюем у цэлых фізічных пікселях: пры 125–150 % край не становіцца паўпразрыстым.
        ratio = cover.devicePixelRatioF()
        size = QSize(w, h) * ratio
        radius = (10 if tile else 8) * ratio
        clip = QPainterPath()
        clip.addRoundedRect(0, 0, size.width(), size.height() + (radius if tile else 0), radius, radius)
        rounded = QPixmap(size)
        rounded.fill(Qt.transparent)
        src = pix.rect()
        src.setSize(size.scaled(pix.size(), Qt.KeepAspectRatio))
        src.moveCenter(pix.rect().center())
        with QPainter(rounded) as painter:
            painter.setRenderHints(QPainter.Antialiasing | QPainter.SmoothPixmapTransform)
            painter.setClipPath(clip)
            painter.drawPixmap(rounded.rect(), pix, src)
        rounded.setDevicePixelRatio(ratio)
        cover.setText("")
        cover.setPixmap(rounded)
        cover.setStyleSheet("padding: 0")
    else:
        cover.setPixmap(QPixmap())
        cover.setText(item["entry"]["name"])
        cover.setStyleSheet(f"background: {COVER_COLORS[zlib.crc32(gid.encode()) % len(COVER_COLORS)]}")


def repolish(w: QWidget, prop: str, value):
    """Змяніць уласцівасць для стыляў (#pill[state=…], #tile[selected=…]) і перамаляваць."""
    w.setProperty(prop, value)
    w.style().unpolish(w)
    w.style().polish(w)
    w.update()


LINK = re.compile(r"https://[^\s<>()\"«»]+")
AUTHOR = re.compile(r"(?:^|: | — )(\w[\w .’'-]{0,79}) \(\Z", re.MULTILINE)


def linkify(text: str, *, credits: bool = False) -> str | None:
    """Тэкст з каталога як HTML з клікабельнымі спасылкамі або None, калі спасылак няма.
    Усё астатняе экрануецца; адрас не з LINK_HOSTS застаецца звычайным тэкстам."""
    out, pos = [], 0
    for m in LINK.finditer(text):
        url = m.group().rstrip(".,;:!?")
        if not catalog.link_url(url):
            continue
        safe = html.escape(url)
        before = text[pos:m.start()]
        pos = m.start() + len(url)
        # У подпісах «Імя (адрас)» спасылкай робім само імя.
        if credits and text.startswith(")", pos) and (author := AUTHOR.search(before)):
            before = before[:author.start(1)]
            label = f"<b>{html.escape(author[1])} ↗</b>"
            pos += 1
        else:
            label = safe
        out += [html.escape(before), f'<a href="{safe}" style="color:#8cbaff">{label}</a>']
    if not out:
        return None
    return "".join([*out, html.escape(text[pos:])]).replace("\n", "<br>")


def show_text(label: QLabel, text: str, *, credits: bool = False):
    rich = linkify(text, credits=credits)
    label.setTextFormat(Qt.RichText if rich else Qt.PlainText)
    label.setText(rich or text)


def open_link(url: str):
    if catalog.link_url(url):
        QDesktopServices.openUrl(QUrl(url))


def item_state(item: dict) -> tuple[str, str]:
    """(state, тэкст) пазнакі гульні: што з перакладам на гэтым камп'ютары."""
    row = item["row"]
    if item.get("busy"):
        return "busy", item["busy"]
    if row is None:
        return "absent", "Гульня не знойдзена"
    if not row["supported"]:
        return "old", "Патрэбны новы лаўнчар"
    if row["state"] == "conflict":
        return "old", "Канфлікт файлаў"
    if row["state"] == "none" and games.windows_only(row):
        return "old", "Толькі для Windows"
    if games.update_available(row):
        return "update", f"Абнаўленне {row['entry']['version']}"
    if row["state"] in ("installed", "unknown"):
        return "installed", "Пераклад усталяваны"
    if row["state"] == "wiped":
        return "wiped", "Зляцеў пасля абнаўлення гульні"
    return "available", "Пераклад даступны"


def needs_update(item: dict) -> bool:
    return item["row"] is not None and games.action(item["row"]) in ("update", "reinstall")


class Job(QObject):
    """Справа ў асобным патоку: fn(log) → вынік; журнал — сігналам."""
    log = Signal(str)
    done = Signal(object)
    failed = Signal(str, bool)          # тэкст, ці гэта Busy (гульня запушчаная)

    def __init__(self, fn):
        super().__init__()
        self.fn = fn

    def run(self):
        try:
            self.done.emit(self.fn(self.log.emit))
        except games.Busy as e:
            self.failed.emit(str(e), True)
        except SystemExit as e:
            self.failed.emit(str(e), False)
        except Exception:
            self.failed.emit(traceback.format_exc(), False)


class Call(QObject):
    """Выклік fn у галоўным патоку. Сігнал Job, злучаны з простай функцыяй, выконвае яе ў
    патоку Job (злучэнне без атрымальніка — прамое), а віджэты і дыялогі з чужога патоку
    падаюць (access violation). Слот гэтага аб'екта — у галоўным патоку: выклік ставіцца ў чаргу."""

    def __init__(self, fn, parent: QObject):
        super().__init__(parent)
        self.fn = fn

    @Slot()
    def zero(self):
        self.fn()

    @Slot(object)
    def one(self, a):
        self.fn(a)

    @Slot(str, bool)
    def two(self, a, b):
        self.fn(a, b)


def divider(vertical=False):
    line = QFrame()
    line.setObjectName("divider")
    if vertical:
        line.setFixedSize(1, 24)
    else:
        line.setFixedHeight(1)
    return line


class FilterTab(QPushButton):
    """Уся ўкладка разам з лічыльнікам — адна кнопка для мышы і клавіятуры."""

    def __init__(self, title: str):
        super().__init__()
        self.setObjectName("tab")
        self.setCheckable(True)
        self.setFocusPolicy(Qt.TabFocus)
        self.setCursor(Qt.PointingHandCursor)
        self.setAccessibleName(title)
        line = QHBoxLayout(self)
        line.setSpacing(8)
        line.setContentsMargins(2, 3, 2, 0)
        self.title = plain(title, "tabText")
        self.count = plain("", "count")
        self.count.setAlignment(Qt.AlignCenter)
        self.count.setFixedHeight(22)
        self.count.hide()
        for label in (self.title, self.count):
            label.setAttribute(Qt.WA_TransparentForMouseEvents)
            line.addWidget(label, 0, Qt.AlignVCenter)
        self.toggled.connect(self.update_style)

    def update_style(self, checked: bool):
        self.setProperty("active", checked)
        for label in (self.title, self.count):
            label.style().unpolish(label)
            label.style().polish(label)
            label.update()

    def set_count(self, n: int):
        self.count.setText(str(n))
        self.count.setVisible(n > 0)
        self.setAccessibleName(f"{self.title.text()} {n}")
        self.updateGeometry()

    def sizeHint(self):
        return self.layout().sizeHint()


class Header(QFrame):
    """На вузкім экране ўкладкі пераходзяць у асобны радок пад пошукам."""

    def __init__(self):
        super().__init__()
        self.setObjectName("topbar")
        self.bar = QGridLayout(self)
        self.bar.setVerticalSpacing(0)
        self.bar.setHorizontalSpacing(34)
        brand = QHBoxLayout()
        brand.setSpacing(7)
        mark = QLabel()
        mark.setPixmap(QIcon(ICON).pixmap(36, 36))
        brand.addWidget(mark)
        brand.addWidget(plain(NAME, "brand"))
        self.rule = divider(True)
        brand.addSpacing(15)
        brand.addWidget(self.rule)
        self.bar.addLayout(brand, 0, 0)

        self.tabs = QHBoxLayout()
        self.tabs.setSpacing(30)
        self.group = QButtonGroup(self)
        self.buttons = []
        for i, title in enumerate(FILTERS):
            tab = FilterTab(title)
            self.group.addButton(tab, i)
            self.buttons.append(tab)
            self.tabs.addWidget(tab)
        self.buttons[0].setChecked(True)
        self.tabs.addStretch()
        self.tools = QHBoxLayout()
        self.tools.setSpacing(11)
        self.tools.addStretch()
        self.search = QLineEdit()
        self.search.setObjectName("search")
        self.search.setPlaceholderText("Пошук гульні")
        self.search.setAccessibleName("Пошук гульні")
        self.search.setClearButtonEnabled(True)
        self.search.setMinimumWidth(128)
        self.search.setMaximumWidth(268)
        self.search.setFixedHeight(37)
        self.search.addAction(icon("search"), QLineEdit.LeadingPosition).triggered.connect(lambda: self.search.setFocus())
        self.tools.addWidget(self.search, 1)
        self.sort_btn = QPushButton(icon("sort", "#f6f7fa"), "")
        self.sort_btn.setObjectName("icon")
        self.sort_btn.setIconSize(QSize(20, 20))
        self.sort_btn.setFixedSize(40, 37)
        self.sort_btn.setCursor(Qt.PointingHandCursor)
        self.sort_menu = QMenu(self.sort_btn)
        self.sort_btn.setMenu(self.sort_menu)
        self.tools.addWidget(self.sort_btn)
        self.refresh = QPushButton()
        self.refresh.setIcon(icon("sync", "#f6f7fa"))
        self.refresh.setIconSize(QSize(20, 20))
        self.refresh.setFixedSize(40, 37)
        self.refresh.setObjectName("icon")
        self.refresh.setToolTip("Абнавіць спіс")
        self.refresh.setAccessibleName("Абнавіць спіс")
        self.refresh.setCursor(Qt.PointingHandCursor)
        self.tools.addWidget(self.refresh)
        self.narrow = None
        self.arrange(False)

    def arrange(self, narrow: bool):
        if narrow == self.narrow:
            return
        if self.narrow is not None:
            self.bar.removeItem(self.tabs)
            self.bar.removeItem(self.tools)
        self.narrow = narrow
        self.rule.setVisible(not narrow)
        self.bar.setContentsMargins(22, 0, 24, 0)
        self.bar.setRowMinimumHeight(0, 54 if narrow else 70)
        for tab in self.buttons:
            tab.setFixedHeight(41 if narrow else 69)
        if narrow:
            self.bar.addLayout(self.tabs, 1, 0, 1, 3)
            self.bar.addLayout(self.tools, 0, 1, 1, 2)
        else:
            self.bar.addLayout(self.tabs, 0, 1)
            self.bar.addLayout(self.tools, 0, 2)
        self.bar.setColumnStretch(1, 1)
        self.bar.setColumnStretch(2, 0 if narrow else 1)


class ElidedLabel(QLabel):
    """Адзін радок без уплыву на шырыню сеткі. У падказцы — увесь тэкст."""

    def __init__(self, name: str):
        super().__init__()
        self.setObjectName(name)
        self.setTextFormat(Qt.PlainText)
        self.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)

    def setText(self, text):
        super().setText(text)
        self.setToolTip("<qt>" + html.escape(text) + "</qt>")

    def paintEvent(self, event):
        short = self.fontMetrics().elidedText(self.text(), Qt.ElideRight, self.width())
        with QPainter(self) as painter:
            painter.setPen(self.palette().windowText().color())
            painter.drawText(self.rect(), Qt.AlignLeft | Qt.AlignVCenter, short)


class Tile(QFrame):
    """Рамка з водступам вакол карткі. Выбар не мяняе памер вокладкі і становішча сеткі."""

    def __init__(self, item: dict, window: "Window"):
        super().__init__(window.grid_scroll.widget())
        self.item, self.window = item, window
        self.gid = item["id"]
        self.setObjectName("tile")
        self.setAttribute(Qt.WA_Hover)
        self.setCursor(Qt.PointingHandCursor)
        v = QVBoxLayout(self)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(0)
        self.cover = plain("", "cover", wrap=True)
        v.addWidget(self.cover)
        base = QFrame()
        base.setObjectName("tileBody")
        self.compact = None
        self.body = QVBoxLayout(base)
        self.name = ElidedLabel("tileName")
        self.name.setText(item["entry"]["name"])
        self.body.addWidget(self.name)
        status = QHBoxLayout()
        status.setSpacing(5)
        self.dot = QFrame()
        self.dot.setObjectName("dot")
        self.dot.setFixedSize(7, 7)
        status.addWidget(self.dot)
        self.pill = ElidedLabel("pill")
        status.addWidget(self.pill, 1)
        self.version = plain("", "version")
        status.addWidget(self.version)
        self.body.addLayout(status)
        self.progress = QProgressBar()
        self.progress.setObjectName("busy")
        self.progress.setRange(0, 0)
        self.progress.setTextVisible(False)
        self.body.addWidget(self.progress)
        v.addWidget(base)
        # не ў самой вокладцы: яе ўласны стыль (set_cover) перайшоў бы і на пазнаку
        self.new = plain("Новы", "newBadge")
        self.new.setParent(self)
        self.new.move(13, 13)
        self.new.setVisible(self.gid not in window.seen and games.is_new(item["entry"]))
        self.update_view()

    def set_width(self, width: int):
        self.new.ensurePolished()
        self.new.adjustSize()               # па-за раскладкай: памер па тэксце са стылем
        if self.minimumWidth() != width:
            self.setFixedWidth(width)
            compact = width < 240
            if compact != self.compact:
                self.compact = compact
                self.name.setStyleSheet("font-size: 14px" if compact else "")
                side = 10 if compact else 14
                self.body.setContentsMargins(side, 11 if compact else 13, side, 13 if compact else 17)
                self.body.setSpacing(7 if compact else 11)
            self.update_cover()
        elif "cover_path" not in self.item:
            self.update_cover()

    def update_cover(self):
        # Шырыня рамкі і водступу зададзеныя ў #tile. Да паказу акна стыль яшчэ не ўжыты.
        self.ensurePolished()
        set_cover(self.cover, self.item, self.contentsRect().width())

    def update_view(self):
        state, text = item_state(self.item)
        self.pill.setText(text)
        for label in (self.dot, self.pill):
            repolish(label, "state", state)
        version = games.installed_version(self.item["row"]) if state == "installed" else None
        self.version.setText(version or "")
        self.version.setVisible(bool(version))
        self.progress.setVisible(bool(self.item.get("busy")))
        percent = self.item.get("percent")
        self.progress.setRange(0, 100 if percent is not None else 0)
        if percent is not None:
            self.progress.setValue(percent)

    def set_selected(self, on: bool):
        if self.property("selected") != on:
            repolish(self, "selected", on)

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton:
            self.window.select(self.gid, clicked=True)
        super().mousePressEvent(event)


class NewsCard(QPushButton):
    """Навінка: вокладка і назва. Уся картка — кнопка, даступная і з клавіятуры."""

    def __init__(self, item: dict, window: "Window"):
        super().__init__()
        self.item = item
        self.setObjectName("newsCard")
        self.setCursor(Qt.PointingHandCursor)
        self.setAccessibleName(f"Новы пераклад: {item['entry']['name']}")
        v = QVBoxLayout(self)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(6)
        self.cover = plain("", "coverSmall", wrap=True)
        self.name = ElidedLabel("newsName")
        self.name.setText(item["entry"]["name"])
        for label in (self.cover, self.name):
            label.setAttribute(Qt.WA_TransparentForMouseEvents)
            v.addWidget(label)
        self.clicked.connect(lambda: window.select(item["id"], clicked=True))

    def set_width(self, width: int):
        set_cover(self.cover, self.item, width)
        self.setFixedSize(width, self.cover.height() + 6 + self.name.sizeHint().height())


class News(QFrame):
    """Паласа «Новыя пераклады» над сеткай: адзін радок, колькі карткаў змесціцца."""

    def __init__(self, window: "Window"):
        super().__init__()
        self.window, self.cards = window, []
        self.setObjectName("news")
        v = QVBoxLayout(self)
        v.setContentsMargins(14, 10, 14, 13)
        v.setSpacing(9)
        head = QHBoxLayout()
        head.setSpacing(8)
        head.addWidget(plain("Новыя пераклады", "newsTitle"))
        self.more = plain("", "sub")
        head.addWidget(self.more)
        head.addStretch()
        self.hide_btn = QPushButton("Схаваць")
        self.hide_btn.setObjectName("ghost")
        self.hide_btn.setCursor(Qt.PointingHandCursor)
        self.hide_btn.setToolTip("Паказаць зноў, калі з'явяцца наступныя пераклады")
        self.hide_btn.clicked.connect(self.dismiss)
        head.addWidget(self.hide_btn)
        v.addLayout(head)
        self.row = QHBoxLayout()
        self.row.setSpacing(GAP)
        self.row.addStretch()
        v.addLayout(self.row)
        self.hide()

    def set_items(self, items: list[dict]):
        for card in self.cards:
            self.row.removeWidget(card)
            card.hide()
            card.deleteLater()
        self.cards = [NewsCard(i, self.window) for i in items]
        for i, card in enumerate(self.cards):
            self.row.insertWidget(i, card)

    def fit(self, width: int):
        """Карткі па шырыні паласы; якія не змясціліся, ёсць у сетцы з пазнакай «Новы»."""
        if not self.cards:
            return
        width -= 28
        n = min(len(self.cards), max(1, (width + GAP) // (126 + GAP)))
        side = min(190, (width + GAP) // n - GAP)
        for i, card in enumerate(self.cards):
            card.setVisible(i < n)
            card.set_width(side)
        rest = len(self.cards) - n
        self.more.setText(f"і яшчэ {rest}" if rest else "")

    def update_covers(self):
        for card in self.cards:
            card.set_width(card.width())

    def dismiss(self):
        games.hide_news([c.item for c in self.cards])
        self.set_items([])
        self.hide()


class Panel(QScrollArea):
    """Вокладка, версія і дзеянне заўсёды перад падрабязнасцямі перакладу."""

    FIELDS = (("changes", "Што новага"), ("contents", "Што перакладзена"),
              ("credits", "Хто пераклаў"), ("replaces", "Замяняе мову"))

    def __init__(self, window: "Window"):
        super().__init__()
        self.window = window
        self.item: dict | None = None
        self.setObjectName("panel")
        self.setWidgetResizable(True)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.setFrameShape(QFrame.NoFrame)
        body = QWidget()
        body.setObjectName("panelBody")
        self.lay = QVBoxLayout(body)
        self.lay.setSpacing(10)
        self.cover = plain("", "coverBig", wrap=True)
        self.lay.addWidget(self.cover)
        self.name = plain("", "detailName", wrap=True)
        self.version = plain("", "detailVersion", wrap=True)
        self.lay.addWidget(self.name)
        meta = QHBoxLayout()
        meta.setSpacing(0)
        meta.addWidget(self.version, 1)
        self.download_icon = QLabel()
        self.download_icon.setPixmap(icon("download").pixmap(16, 16))
        self.download_icon.setContentsMargins(8, 0, 4, 0)
        self.downloads = plain("", "detailVersion")
        for label in (self.download_icon, self.downloads):
            label.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Preferred)
            meta.addWidget(label, 0, Qt.AlignVCenter)
        self.lay.addLayout(meta)
        self.pill = plain("", "pill", wrap=True)
        self.lay.addWidget(self.pill)
        self.note = plain("", "note", wrap=True)
        self.lay.addWidget(self.note)
        self.lay.addSpacing(3)
        self.primary = QPushButton()
        self.primary.setObjectName("primary")
        self.primary.setFixedHeight(46)
        self.primary.setIconSize(QSize(20, 20))
        self.primary.clicked.connect(self.on_primary)
        self.store = QPushButton(icon("out"), "Старонка ў краме")
        self.store.setFixedHeight(42)
        self.store.clicked.connect(self.open_store)
        self.lay.addWidget(self.primary)
        self.lay.addWidget(self.store)
        self.hint = plain("", "hint", wrap=True)
        self.lay.addWidget(self.hint)
        self.folder_q = plain("Гульня ўсталявана ў іншае месца?", "sub", wrap=True)
        self.lay.addWidget(self.folder_q)
        self.folder = QPushButton(icon("folder", "#8cbaff"), "Пазначыць папку гульні")
        self.folder.setObjectName("link")
        self.folder.clicked.connect(window.pick_folder)
        self.lay.addWidget(self.folder)

        self.lay.addSpacing(6)
        self.lay.addWidget(divider())
        self.fields = {}
        for key, caption in self.FIELDS:
            box = QWidget()
            fl = QVBoxLayout(box)
            fl.setContentsMargins(0, 6, 0, 0)
            fl.setSpacing(7)
            fl.addWidget(plain(caption, "caption"))
            value = plain("", "value", wrap=True)
            value.setTextInteractionFlags(Qt.LinksAccessibleByMouse | Qt.LinksAccessibleByKeyboard)
            value.linkActivated.connect(open_link)
            fl.addWidget(value)
            self.lay.addWidget(box)
            self.fields[key] = (box, value)
        self.history = QPushButton(icon("log", "#8cbaff"), "Гісторыя змен")
        self.history.setObjectName("link")
        self.history.setCursor(Qt.PointingHandCursor)
        self.history.clicked.connect(self.show_history)
        self.lay.addWidget(self.history, 0, Qt.AlignLeft)
        self.lay.addStretch()
        self.page = QPushButton(icon("out", "#8cbaff"), "Старонка перакладу")
        self.page.setObjectName("link")
        self.page.clicked.connect(lambda: self.item and self.item["entry"].get("page")
                                  and QDesktopServices.openUrl(QUrl(self.item["entry"]["page"])))
        self.remove = QPushButton("Выдаліць пераклад")
        self.remove.setObjectName("remove")
        self.remove.clicked.connect(lambda: self.item and window.run_action(self.item["id"], "remove"))
        self.links = QBoxLayout(QBoxLayout.LeftToRight)
        self.links.setSpacing(0)
        self.links.addWidget(self.page, 0, Qt.AlignLeft)
        self.links.addStretch()
        self.links.addWidget(self.remove, 0, Qt.AlignRight)
        self.lay.addLayout(self.links)
        for b in (self.primary, self.store, self.remove, self.page, self.folder):
            b.setCursor(Qt.PointingHandCursor)
        self.setWidget(body)
        self.set_compact(False)
        self.show_item(None)

    def show_history(self):
        if not self.item:
            return
        e = self.item["entry"]
        dialog = QDialog(self)
        dialog.setWindowTitle("Гісторыя змен — " + e["name"])
        dialog.resize(min(610, self.window.width() - 48), min(540, self.window.height() - 50))
        layout = QVBoxLayout(dialog)
        layout.setContentsMargins(20, 16, 20, 16)
        layout.addWidget(plain(e["name"], "detailName", wrap=True))
        browser = QTextBrowser()
        browser.setOpenLinks(False)
        parts = []
        for version, date, body in games.change_history(self.item["id"], e):
            title = f"Версія {version}" + (f"  ·  {date}" if date else "")
            lines = html.escape(body or "Апісання змен няма.").replace("\n", "<br>")
            parts.append(f'<p style="color:#8cbaff"><b>{html.escape(title)}</b></p><p>{lines}</p>')
        browser.setHtml("<br>".join(parts))
        layout.addWidget(browser)
        close = QPushButton("Закрыць")
        close.clicked.connect(dialog.accept)
        layout.addWidget(close, 0, Qt.AlignRight)
        dialog.setAttribute(Qt.WA_DeleteOnClose)
        dialog.open()

    def set_compact(self, compact: bool):
        width, margin = (300, 16) if compact else (359, 23)
        if self.minimumWidth() == width:
            return
        self.setFixedWidth(width)
        self.lay.setContentsMargins(margin, margin, margin, margin)
        self.lay.setSpacing(5 if compact else 11)
        self.name.setStyleSheet("font-size: 18px" if compact else "")
        self.links.setDirection(QBoxLayout.TopToBottom if compact else QBoxLayout.LeftToRight)
        self.links.setAlignment(self.remove, Qt.AlignLeft if compact else Qt.AlignRight)
        self.page.setLayoutDirection(Qt.LeftToRight if compact else Qt.RightToLeft)
        if self.item:
            self.update_cover()

    def update_cover(self):
        # Рэзерв пад пракрутку патрэбны толькі тады, калі яна сапраўды ёсць.
        w = min(self.width() - 1, self.viewport().width()) - 2 * self.lay.contentsMargins().left()
        if w > 0:
            set_cover(self.cover, self.item, w)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if self.item:
            self.update_cover()

    def show_downloads(self):
        total = self.item.get("downloads") if self.item else None
        self.download_icon.setVisible(total is not None)
        self.downloads.setVisible(total is not None)
        if total is None:
            self.downloads.clear()
            return
        count = f"{total:,}".replace(",", "\u202f")
        self.downloads.setText(count)
        title = f"Спампоўванняў за ўсе версіі — {count}"
        self.downloads.setAccessibleName(title)
        date = catalog.show_date(self.window.stats.get("date"))
        tip = (f"{title}\nGitHub Releases · {date}\nПакеты і ўсталёўшчыкі, "
               "у тым ліку абнаўленні і паўторныя спампоўванні.")
        self.download_icon.setToolTip(tip)
        self.downloads.setToolTip(tip)

    def show_item(self, item: dict | None):
        if item is not self.item:
            self.verticalScrollBar().setValue(0)
        self.item = item
        self.show_downloads()
        self.setVisible(item is not None)
        if item is None:
            return
        e, row = item["entry"], item["row"]
        self.update_cover()
        self.name.setText(e["name"])
        state, text = item_state(item)
        self.pill.setText(text)
        repolish(self.pill, "state", state)
        self.pill.setVisible(state not in ("installed", "available"))
        installed = games.installed_version(row) if row is not None else None
        local_newer = installed and catalog.newer(installed, e["version"])
        version = f"Версія {installed if local_newer else e['version']}"
        if e.get("engine") == external.NAME:
            version = "Пераклад супольнасці\n" + version
        if e.get("date") and not local_newer:
            version += f"    ·    {catalog.show_date(e['date'])}"
        if row is not None and games.update_available(row):
            version += f" (у вас {installed})"
        self.version.setText(version)
        values = dict(e)
        if not needs_update(item):
            values["changes"] = ""
        if state == "installed" and e.get("language_name") == e.get("replaces"):
            values["replaces"] = ""
        for key, (box, value) in self.fields.items():
            show_text(value, str(values.get(key) or ""), credits=key == "credits")
            box.setVisible(bool(values.get(key)))
        notes = games.notes(row) if row is not None else []
        self.note.setText("\n".join(n[:1].upper() + n[1:] for n in notes))
        self.note.setVisible(bool(notes))
        self.update_buttons()

    def update_buttons(self):
        item = self.item
        if item is None:
            return
        row, busy = item["row"], self.window.busy
        act = games.action(row) if row is not None else None
        installed = row is not None and row["state"] in ("installed", "unknown")
        if act:
            self.primary.setIcon(icon("download", "#ffffff"))
            self.primary.setText(ACTION_LABEL[act].format(v=item["entry"]["version"]))
        elif installed and games.launch_url(row):
            self.primary.setIcon(icon("play", "#ffffff"))
            self.primary.setText("Запусціць гульню")
        self.primary.setVisible(bool(act) or (installed and bool(games.launch_url(row))))
        page = games.store_page(item["entry"])
        self.store.setVisible(row is None and page is not None)
        if page:
            self.store.setText(f"Старонка ў {page[0]}")
        self.remove.setVisible(row is not None and row["state"] in ("installed", "unknown", "wiped"))
        self.folder.setVisible(row is None)
        self.folder_q.setVisible(row is None)
        community = item["entry"].get("engine") == external.NAME
        self.page.setText("Праект аўтара" if community else "Старонка перакладу")
        self.page.setVisible(bool(item["entry"].get("page")))
        lang = item["entry"].get("language_name")
        self.hint.setText(f"У гульні выберыце мову «{lang}»." if installed and lang else "")
        self.hint.setVisible(installed and bool(lang))
        for b in (self.primary, self.remove, self.folder):
            b.setEnabled(not busy)

    def on_primary(self):
        item = self.item
        if item is None or item["row"] is None:
            return
        if games.action(item["row"]):
            self.window.run_action(item["id"], "install")
        else:
            QDesktopServices.openUrl(QUrl(games.launch_url(item["row"])))

    def open_store(self):
        page = games.store_page(self.item["entry"]) if self.item else None
        if page:
            QDesktopServices.openUrl(QUrl(page[1]))


class Window(QMainWindow):
    def __init__(self, catalog_src: str = catalog.CATALOG_URL, apps: dict | None = None,
                 root: str | None = None):
        super().__init__()
        self.catalog_src, self.apps = catalog_src, apps
        self.items: list[dict] = []
        self.tiles: list[Tile] = []
        settings = games.load_settings()
        view = settings.get("view")
        view = view if isinstance(view, dict) else {}
        self.selected = view.get("game") if isinstance(view.get("game"), str) else None
        self.last_game = self.selected
        self.seen = games.seen_news()
        self.busy = False
        self.cols = 0
        self.threads: list[tuple[QThread, Job]] = []
        self.root = root                # раскладка з запускальнікам (update.root_of) або None
        self.preparing = False          # спампоўваецца новы лаўнчар
        self.covers_loading = False     # спампоўваюцца вокладкі з каталога
        self.stats = games.cached_stats() if self.catalog_src == catalog.CATALOG_URL else {}
        self.stats_loading = False
        self.stats_timer = QTimer(self)
        self.stats_timer.timeout.connect(self.load_stats)
        self.closing = False            # акно зачыняецца: фонавыя справы не бяруцца за наступнае
        self.launcher_ready: str | None = None
        self.launcher_tried: set[str] = set()   # версіі, якія ўжо спрабавалі спампаваць у гэтым сеансе
        self.setWindowTitle(f"{NAME} {VERSION} — {TITLE}")
        self.setMinimumSize(640, 480)
        screen = self.screen().availableGeometry()
        width, height = view.get("width"), view.get("height")
        self.resize(min(width if type(width) is int and width >= 640 else 1216, screen.width() - 48),
                    min(height if type(height) is int and height >= 480 else 796, screen.height() - 72))
        self.restore_maximized = view.get("maximized") is True
        self.setStyleSheet(STYLE)
        self.header = Header()
        self.filter_group = self.header.group
        self.chips = self.header.buttons
        tab = view.get("tab")
        if type(tab) is int and 0 <= tab < len(self.chips):
            self.chips[tab].setChecked(True)
        self.sort_actions = {}
        for mode, title in SORTS.items():
            # Дзеянні належаць акну, каб PySide6 не губляў спасылкі на іх пры паказе меню.
            action = QAction(title, self)
            self.header.sort_menu.addAction(action)
            action.setCheckable(True)
            action.triggered.connect(lambda checked, key=mode: self.sort_by(key))
            self.sort_actions[mode] = action
        mode = view.get("sort")
        self.sort_by(mode if isinstance(mode, str) and mode in SORTS else "default")
        self.sort_actions["popular"].setEnabled(False)
        self.search = self.header.search
        self.refresh_btn = self.header.refresh
        self.filter_group.idClicked.connect(self.change_tab)
        self.search.textChanged.connect(lambda _: self.relayout(force=True))
        self.refresh_btn.clicked.connect(self.load)
        self.tile_width = self.news_width = 0

        # --- палосы: новы лаўнчар, пераезд у сталае месца і абнаўленні перакладаў
        self.launcher_bar, self.launcher_label, self.launcher_btn = self.banner(
            "bannerLauncher", "Спампаваць", self.on_launcher_btn)
        self.move_bar, self.move_label, self.move_btn = self.banner(
            "bannerLauncher", "Перанесці", self.move_launcher)
        self.update_bar, self.update_label, self.update_all_btn = self.banner(
            "banner", "Абнавіць усё", self.update_all)
        self.auto_update = QPushButton("Аўтаабнаўленне перакладаў")
        self.auto_update.setObjectName("autoUpdate")
        self.auto_update.setCheckable(True)
        self.auto_update.setCursor(Qt.PointingHandCursor)
        self.auto_update.setIconSize(QSize(32, 18))
        self.auto_update.toggled.connect(self.show_auto_update)
        self.auto_update.clicked.connect(self.save_auto_update)
        self.auto_update.setChecked(settings.get("auto_update_translations") is True)
        self.show_auto_update(self.auto_update.isChecked())
        self.update_bar.layout().insertWidget(1, self.auto_update)
        self.summary_bar, self.summary_label, self.summary_btn = self.banner(
            "banner", "Адкрыць журнал", self.open_journal)
        dismiss = QPushButton("×")
        dismiss.setAccessibleName("Схаваць зводку")
        dismiss.setFixedSize(28, 28)
        dismiss.setObjectName("dismiss")
        dismiss.clicked.connect(self.dismiss_summary)
        self.summary_bar.layout().addWidget(dismiss)

        # --- сетка і панэль гульні
        grid_host = QWidget()
        grid_host.setObjectName("page")
        gv = QVBoxLayout(grid_host)
        gv.setContentsMargins(GRID_MARGIN, GRID_MARGIN, GRID_MARGIN, GRID_MARGIN)
        gv.setSpacing(10)
        self.message = plain("", "empty", wrap=True)
        self.message.setAlignment(Qt.AlignCenter)
        self.message_sub = plain("", "sub", wrap=True)
        self.message_sub.setAlignment(Qt.AlignCenter)
        self.info = plain("", "sub", wrap=True)
        for w in (self.message, self.message_sub, self.info):
            w.setVisible(False)
            gv.addWidget(w)
        self.news = News(self)
        self.news_day = time.localtime()[:3]
        self.news_clock = QTimer(self)
        self.news_clock.timeout.connect(self.check_news_day)
        self.news_clock.start(60_000)
        gv.addWidget(self.news)
        grid_row = QHBoxLayout()
        self.grid = QGridLayout()
        self.grid.setSpacing(GAP)
        grid_row.addLayout(self.grid)
        grid_row.addStretch()
        gv.addLayout(grid_row)
        gv.addStretch()
        self.grid_scroll = QScrollArea()
        self.grid_scroll.setWidgetResizable(True)
        self.grid_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.grid_scroll.setFrameShape(QFrame.NoFrame)
        self.grid_scroll.setWidget(grid_host)
        self.panel = Panel(self)
        self.grid_scroll.viewport().installEventFilter(self)
        middle = QHBoxLayout()
        middle.setContentsMargins(0, 0, 0, 0)
        middle.setSpacing(0)
        middle.addWidget(self.grid_scroll, 1)
        middle.addWidget(self.panel)

        # --- журнал (згорнуты) і ніжняя панэль
        self.journal = Journal()
        self.log_view = self.journal.raw
        self.journal.retry.connect(self.retry)
        bottom = QFrame()
        bottom.setObjectName("bottombar")
        bl = QHBoxLayout(bottom)
        bl.setContentsMargins(20, 8, 22, 8)
        bl.setSpacing(18)
        self.folder_link = QPushButton(icon("folder"), "Пазначыць папку гульні")
        self.folder_link.clicked.connect(self.pick_folder)
        self.folder_link.hide()
        self.log_btn = QPushButton(icon("log"), "Журнал")
        self.log_btn.setCheckable(True)
        self.log_btn.toggled.connect(self.toggle_journal)
        self.journal.unread_changed.connect(self.show_unread)
        self.show_unread(self.journal.unread())
        self.status = ElidedLabel("status")
        self.ask = QPushButton(icon("out"), "Пытанні і памылкі ў Telegram")
        self.ask.setLayoutDirection(Qt.RightToLeft)
        self.ask.setToolTip(catalog.FEEDBACK)
        self.ask.clicked.connect(lambda: QDesktopServices.openUrl(QUrl(catalog.FEEDBACK)))
        for b in (self.folder_link, self.log_btn, self.ask):
            b.setObjectName("ghost")
            b.setIconSize(QSize(20, 20))
            b.setCursor(Qt.PointingHandCursor)
        bl.addWidget(self.folder_link)
        bl.addWidget(self.log_btn)
        bl.addWidget(self.status, 1)
        bl.addWidget(self.ask)
        bl.addWidget(divider(True))
        bl.addWidget(plain(f"belloc  {VERSION}", "version"))

        body = QWidget()
        v = QVBoxLayout(body)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(0)
        for w in (self.header, self.launcher_bar, self.move_bar, self.update_bar, self.summary_bar):
            v.addWidget(w)
        library = QWidget()
        library.setLayout(middle)
        library.setMinimumHeight(76)
        self.split = QSplitter(Qt.Vertical)
        self.split.setChildrenCollapsible(False)
        self.split.setHandleWidth(6)
        self.split.addWidget(library)
        self.split.addWidget(self.journal)
        self.split.setStretchFactor(0, 1)
        v.addWidget(self.split, 1)
        self.journal_height = None
        v.addWidget(bottom)
        self.setCentralWidget(body)
        self.grid_scroll.setFocus()

    def banner(self, name: str, button: str, slot):
        frame = QFrame()
        frame.setObjectName(name)
        lay = QHBoxLayout(frame)
        lay.setContentsMargins(16, 7, 12, 7)
        label = plain("", wrap=True)
        lay.addWidget(label, 1)
        btn = QPushButton(button)
        btn.setObjectName("bannerBtn")
        btn.setCursor(Qt.PointingHandCursor)
        btn.clicked.connect(slot)
        lay.addWidget(btn)
        frame.setVisible(False)
        return frame, label, btn

    def resizeEvent(self, event):
        super().resizeEvent(event)
        narrow = self.width() < 970
        self.header.arrange(narrow)
        self.panel.set_compact(self.width() < 1120)
        self.ask.setText("Telegram" if narrow else "Пытанні і памылкі ў Telegram")
        self.folder_link.setText("Папка гульні" if narrow else "Пазначыць папку гульні")

    # ------------------------------------------------------------ сетка
    def check_news_day(self):
        """Акно засталося адкрытым на ноч. Абнавіць пазнакі без сеткі і праверкі гульняў."""
        today = time.localtime()[:3]
        if self.news_day != today:
            self.news_day = today
            for tile in self.tiles:
                tile.new.setVisible(tile.gid not in self.seen and games.is_new(tile.item["entry"]))
            self.news.set_items(games.news(self.items))
            self.relayout(force=True)

    def change_tab(self, tab):
        if tab == 2:
            self.summary_bar.hide()
        self.update_counts()
        self.relayout(force=True)

    def show_auto_update(self, enabled):
        self.auto_update.setIcon(switch_icon(enabled))
        state = "Уключана" if enabled else "Выключана"
        self.auto_update.setToolTip(
            f"{state}. Пры запуску і абнаўленні спіса аўтаматычна абнаўляць і аднаўляць "
            "усе раней усталяваныя пераклады. Налады самога лаўнчара не змяняюцца.")

    def save_auto_update(self, enabled):
        settings = games.load_settings()
        settings["auto_update_translations"] = enabled
        try:
            games.save_settings(settings)
        except OSError as exc:
            self.auto_update.setChecked(False)
            self.show_error(f"{exc}\nНе ўдалося захаваць выбар. У гэтым сеансе аўтаабнаўленне выключана.")
            return
        self.status.setText("Пераклады абновяцца пры наступнай праверцы спіса." if enabled else
                            "Аўтаабнаўленне перакладаў выключана.")

    def sort_by(self, mode):
        self.sort_mode = mode
        for key, action in self.sort_actions.items():
            action.setChecked(mode == key)
        hint = "Сартаванне · " + SORTS[mode]
        self.header.sort_btn.setToolTip(hint)
        self.header.sort_btn.setAccessibleName(hint)
        if self.items:
            games.sort_items(self.items, mode)
            by_id = {t.gid: t for t in self.tiles}
            self.tiles = [by_id[i["id"]] for i in self.items]
            self.relayout(force=True)
            if self.selected:
                self.grid_scroll.ensureWidgetVisible(by_id[self.selected], 0, 8)

    def eventFilter(self, obj, event):
        try:
            if event.type() == QEvent.Resize and obj is self.grid_scroll.viewport():
                self.relayout()
        except RuntimeError:                # акно ўжо разбураецца (выхад з праграмы)
            return False
        return super().eventFilter(obj, event)

    def matches(self, item: dict) -> bool:
        q = self.search.text().strip().casefold()
        if q and q not in item["entry"]["name"].casefold():
            return False
        f = self.filter_group.checkedId()
        return f == 0 or (f == 1 and item["row"] is not None) or (f == 2 and needs_update(item))

    def relayout(self, force: bool = False):
        """Карткі ў сетку па шырыні акна; пры змене фільтра — і што паказваць."""
        # Колькасць слупкоў не залежыць ад з'яўлення паласы пракруткі.
        width = self.grid_scroll.viewport().width() - 2 * GRID_MARGIN
        available = self.grid_scroll.width() - 2 * GRID_MARGIN
        minimum = 212 if self.width() < 1120 else 235
        cols = max(1, (available + GAP) // (minimum + GAP))
        tile_width = max(180, min(320, (width + GAP) // cols - GAP))
        if not force and cols == self.cols and tile_width == self.tile_width and width == self.news_width:
            return
        self.news_width = width
        self.news.setVisible(bool(self.news.cards) and self.filter_group.checkedId() == 0
                             and not self.search.text().strip())
        self.news.fit(width)
        self.cols, self.tile_width = cols, tile_width
        while self.grid.count():
            self.grid.takeAt(0)
        shown = [t for t in self.tiles if self.matches(t.item)]
        for t in self.tiles:
            t.setVisible(t in shown)
        for i, t in enumerate(shown):
            t.set_width(tile_width)
            self.grid.addWidget(t, i // cols, i % cols, Qt.AlignTop | Qt.AlignLeft)
        if self.items and not shown:
            if self.filter_group.checkedId() == 2 and not self.search.text().strip():
                self.show_message("Абнаўленняў няма", "Новыя версіі ўсталяваных перакладаў з’явяцца тут.")
            else:
                self.show_message("Нічога не знойдзена", "Змяніце пошук або фільтр.")
        elif self.items:
            self.show_message("", "")
        if force:
            target = next((t for t in shown if t.gid == self.selected), shown[0] if shown else None)
            if target is None or self.panel.item is not target.item:
                self.select(target.gid if target else None)

    def show_message(self, title: str, sub: str):
        self.message.setText(title)
        self.message.setVisible(bool(title))
        self.message_sub.setText(sub)
        self.message_sub.setVisible(bool(sub))

    def tile(self, gid: str) -> Tile | None:
        return next((t for t in self.tiles if t.gid == gid), None)

    def select(self, gid: str | None, *, clicked: bool = False):
        """Аўтавыбар пры запуску і пошуку не здымае пазнаку «Новы»."""
        self.selected = gid
        if gid:
            self.last_game = gid
        for t in self.tiles:
            t.set_selected(t.gid == gid)
        item = next((i for i in self.items if i["id"] == gid), None)
        self.panel.show_item(item)
        t = self.tile(gid) if gid else None
        if t is not None:
            self.grid_scroll.ensureWidgetVisible(t, 0, 8)
            if clicked and not t.new.isHidden():
                t.new.hide()
                self.seen.add(t.gid)
                try:
                    games.save_seen_news(self.seen)
                except OSError as exc:
                    self.log(f"Не ўдалося захаваць прагляд навінкі: {exc}")

    def update_counts(self):
        n_pc = sum(1 for i in self.items if i["row"] is not None)
        n_upd = sum(1 for i in self.items if needs_update(i))
        for chip, n in zip(self.chips, (len(self.items), n_pc, n_upd)):
            chip.set_count(n)
        self.update_bar.setVisible(self.filter_group.checkedId() == 2 or (n_upd > 0 and self.summary_bar.isHidden()))
        self.update_all_btn.setVisible(n_upd > 0)
        self.update_label.setText("Налады абнаўленняў")
        if n_upd:
            self.update_label.setText(f"Абнаўленні перакладаў: {n_upd}" if n_upd > 1
                                      else "Ёсць абнаўленне перакладу")
        self.update_all_btn.setEnabled(not self.busy)

    def refresh_item(self, gid: str):
        t = self.tile(gid)
        if t:
            t.update_view()
        if gid == self.selected:
            self.panel.show_item(self.panel.item)
        self.update_counts()
        if self.filter_group.checkedId() == 2:
            self.relayout(force=True)

    # ------------------------------------------------------------ фон
    def start(self, fn, on_done, on_failed=None):
        """fn(log) у асобным патоку; можа ісці некалькі адначасова (спіс і спампоўка лаўнчара)."""
        thread, job = QThread(), Job(fn)
        job.moveToThread(thread)
        thread.started.connect(job.run)
        job.log.connect(self.log)
        done, failed = Call(on_done, self), Call(on_failed or self.show_error, self)
        job.done.connect(done.one)                     # у галоўным патоку — гл. Call
        job.failed.connect(failed.two)
        for sig in (job.done, job.failed):
            sig.connect(thread.quit)
        pair = (thread, job)
        self.threads.append(pair)

        def finished():
            if pair in self.threads:
                self.threads.remove(pair)
            for c in (done, failed, end):
                c.deleteLater()
        end = Call(finished, self)
        thread.finished.connect(end.zero)
        thread.start()

    def wait_threads(self, timeout: float) -> bool:
        """Дачакацца фонавых спраў (start), апрацоўваючы падзеі; True — усе скончыліся."""
        end = time.monotonic() + timeout
        while self.threads and time.monotonic() < end:
            QApplication.processEvents()
            time.sleep(0.02)
        QApplication.processEvents()
        return not self.threads

    def closeEvent(self, event):
        if self.busy:
            self.status.setText("Дачакайцеся заканчэння аперацыі перад выхадам.")
            event.ignore()
            return
        size = self.normalGeometry().size() if self.isMaximized() else self.size()
        settings = games.load_settings()
        settings["view"] = dict(width=size.width(), height=size.height(), maximized=self.isMaximized(),
                                tab=self.filter_group.checkedId(), game=self.last_game, sort=self.sort_mode)
        try:
            games.save_settings(settings)
        except OSError as exc:
            self.log(f"Не ўдалося захаваць налады акна: {exc}")
        self.closing = True
        super().closeEvent(event)

    def log(self, text: str):
        self.log_view.appendPlainText(text)
        last = text.strip().splitlines()[-1] if text.strip() else ""
        if last:
            self.status.setText(last)

    def show_unread(self, count):
        self.log_btn.setText(f"Журнал  • {count}" if count else "Журнал")
        repolish(self.log_btn, "unread", bool(count))

    def toggle_journal(self, show):
        if show:
            self.dismiss_summary()
            height = self.journal_height or min(360, self.split.height() * 3 // 5)
            self.journal.open(True)
            self.split.setSizes([max(76, self.split.height() - height - self.split.handleWidth()), height])
        else:
            self.journal_height = self.journal.height()
            self.journal.open(False)

    def open_journal(self):
        if self.log_btn.isChecked():
            self.journal.filter(False)
            self.dismiss_summary()
        else:
            self.log_btn.setChecked(True)

    def dismiss_summary(self):
        self.summary_bar.hide()
        self.update_counts()

    def retry(self, event):
        if self.busy or not self.refresh_btn.isEnabled():
            return
        tile = self.tile(event.gid)
        row = tile.item["row"] if tile else None
        if row is None:
            self.status.setText("Гульня не знойдзена. Абнавіце спіс ці пазначце папку гульні.")
            return
        games.refresh(row)
        self.refresh_item(event.gid)
        remove = event.action == "remove"
        if (remove and row["state"] == "none") or (not remove and games.action(row) is None):
            self.status.setText("Дзеянне больш не патрэбнае або недаступнае.")
            return
        self.run_action(event.gid, "remove" if remove else "install")

    def show_error(self, text: str, busy: bool = False):
        self.log(text)
        (QMessageBox.warning if busy else QMessageBox.critical)(self, NAME, text.strip().splitlines()[-1])

    def set_busy(self, busy: bool):
        self.busy = busy
        self.journal.busy = busy
        if not self.journal.isHidden():
            self.journal.render(keep_scroll=True)
        self.refresh_btn.setEnabled(not busy)
        self.folder_link.setEnabled(not busy)
        self.update_all_btn.setEnabled(not busy)
        self.auto_update.setEnabled(not busy)
        self.launcher_btn.setEnabled(not busy)          # перазапуск — не пасярэдзіне ўсталёўкі
        self.move_btn.setEnabled(not busy)
        self.panel.update_buttons()

    # ------------------------------------------------------------ спіс
    def load(self):
        self.refresh_btn.setEnabled(False)
        self.summary_bar.hide()
        self.status.setText("Загружаю каталог перакладаў і шукаю гульні…")

        def work(log):
            cat = catalog.fetch(self.catalog_src)
            if cat is None:
                raise SystemExit("Не атрымалася загрузіць каталог перакладаў — праверце інтэрнэт.")
            # з падстаўленым спісам гульняў (тэсты) крамы не правяраем
            store_ok = True if self.apps is not None else games.store_found()
            if not self.preparing:
                update.cleanup(self.root, VERSION)      # старыя app-<версія>/
            return cat, games.scan(cat, self.apps), store_ok

        def failed(text, busy):
            self.refresh_btn.setEnabled(True)
            self.status.setText("Каталог недаступны")
            event = Event("belloc.catalog", "Каталог перакладаў", "catalog", stage="Загрузка")
            self.journal.begin(event)
            self.journal.finish(event, "error", text)
            self.show_error(text, busy)
        self.start(work, self.show_games, failed)

    # ------------------------------------------------------------ сам лаўнчар
    def on_launcher_btn(self):
        if self.launcher_ready:
            self.restart_launcher()
            return
        upd = catalog.launcher_update(getattr(self, "cat", None), VERSION)
        if upd:
            QDesktopServices.openUrl(QUrl(catalog.LINUX_DOCS if self.from_source() else upd["page"]))

    def from_source(self) -> bool:
        """Лаўнчар з зыходнікаў на Linux (git, Nix, пакет): zip рэліза — для Windows, абнаўляюцца іначай."""
        return self.root is None and sys.platform != "win32"

    def show_launcher(self, cat):
        """Палосы пра сам лаўнчар: «гатовы — перазапусціць», «ёсць новы — спампаваць»,
        «перанесці ў сталае месца»."""
        upd = catalog.launcher_update(cat, VERSION)
        auto = update.can_update(self.root)
        self.move_bar.setVisible(self.root is not None and not auto)
        self.move_label.setText("Лаўнчар запушчаны не са сталага месца і сам не абнаўляецца. "
                                "Перанясіце яго — з'явяцца ярлыкі на працоўным стале і ў «Пуску».")
        if upd and auto and upd.get("package") and not self.launcher_ready:
            if update.ready(self.root, upd["version"]):
                self.launcher_ready = upd["version"]
            elif not self.preparing and upd["version"] not in self.launcher_tried:
                self.prepare_launcher(upd)
        if self.launcher_ready:
            self.launcher_label.setText(f"Лаўнчар {self.launcher_ready} гатовы — "
                                        "ён запусціцца сам наступным разам або зараз пасля перазапуску")
            self.launcher_btn.setText("Перазапусціць")
            self.launcher_btn.setToolTip("")
            self.launcher_bar.setVisible(True)
        elif upd and not (auto and self.preparing):
            self.launcher_label.setText(f"Ёсць новы лаўнчар {upd['version']} (у вас {VERSION})"
                                        + (f": {upd['changes']}" if upd.get("changes") else ""))
            self.launcher_btn.setText("Як абнавіць" if self.from_source() else "Спампаваць")
            self.launcher_btn.setToolTip(catalog.LINUX_DOCS if self.from_source() else upd["page"])
            self.launcher_bar.setVisible(True)
        else:
            self.launcher_bar.setVisible(False)

    def prepare_launcher(self, upd: dict):
        """Новы лаўнчар — у фоне: спампоўка, самаправерка, пераключэнне (update.prepare)."""
        self.preparing = True
        event = Event("belloc.launcher", "Лаўнчар belloc", "launcher", VERSION, upd["version"],
                      stage="Падрыхтоўка абнаўлення")
        self.journal.begin(event)
        self.launcher_tried.add(upd["version"])          # не атрымалася — да наступнага запуску не паўтараем

        def done(version):
            self.preparing = False
            self.journal.finish(event, "ok")
            self.launcher_ready = version
            self.show_launcher(getattr(self, "cat", None))

        def failed(text, busy):
            self.preparing = False
            self.journal.finish(event, "error", text)
            self.log(text)                                  # без дыялогу: застаецца «Спампаваць»
            self.status.setText(f"Лаўнчар {upd['version']} не абноўлены — гл. журнал")
            self.show_launcher(getattr(self, "cat", None))
        self.start(lambda log: update.prepare(upd, self.root, self.catalog_src, log), done, failed)

    def restart_launcher(self):
        if self.busy:
            return
        update.restart(self.root)
        self.close()

    def move_launcher(self):
        """Пераезд у %LOCALAPPDATA% з ярлыкамі; потым — запуск адтуль, гэтае акно зачыняецца."""
        if self.busy or self.root is None:
            return
        self.set_busy(True)
        old = self.root

        def done(dst):
            self.set_busy(False)
            QMessageBox.information(self, NAME, f"Лаўнчар перанесены ў {dst}.\n"
                                    "Ярлыкі belloc — на працоўным стале і ў «Пуску»; цяпер ён "
                                    f"абнаўляецца сам.\n\nСтарую папку можна выдаліць:\n{old}")
            update.restart(dst)
            self.close()

        def failed(text, busy):
            self.set_busy(False)
            self.show_error(text, busy)
        self.start(lambda log: update.migrate(old, VERSION, log=log), done, failed)

    # ------------------------------------------------------------ спіс
    def show_games(self, result):
        cat, rows, store_ok = result
        self.cat = cat
        if any(group[0].action == "catalog" and group[0].result == "error" for group in self.journal.groups()):
            event = Event("belloc.catalog", "Каталог перакладаў", "catalog")
            self.journal.begin(event)
            self.journal.finish(event, "ok")
        self.show_launcher(cat)
        self.refresh_btn.setEnabled(True)
        for t in self.tiles:
            t.hide()
            t.deleteLater()
        by_id = {r["id"]: r for r in rows}
        self.items = [{"id": gid, "entry": e, "row": by_id.get(gid), "appid": e.get("stores", {}).get("steam")}
                      for gid, e in cat.get("games", {}).items()]
        self.attach_stats()
        games.sort_items(self.items, self.sort_mode)
        self.tiles = [Tile(i, self) for i in self.items]
        self.news.set_items(games.news(self.items))

        if not self.items:
            self.show_message("Каталог перакладаў пакуль пусты",
                              "Пераклады з'явяцца тут, як толькі выйдуць. Каб праверыць зноў — кнопка ⟳ уверсе.")
        self.info.setVisible(bool(self.items) and (not store_ok or not rows))
        self.info.setText("Ні Steam, ні Epic не знойдзены. Калі гульня ўсталявана іначай — выберыце яе і пазначце папку."
                          if not store_ok else
                          "Ніводнай гульні з каталога няма на гэтым камп'ютары — гэта ўсе пераклады, якія ёсць.")
        self.folder_link.setVisible(bool(self.items))
        self.update_counts()
        self.relayout(force=True)
        self.status.setText("")
        self.load_covers()
        self.load_stats()
        # Толькі пры яўнай згодзе, у тым ліку для перакладаў, якія зляцелі пасля абнаўлення гульні.
        auto = [(i["id"], "install") for i in self.items if needs_update(i)]
        if auto and self.auto_update.isChecked() and not self.busy:
            self.run_queue(auto, auto=True)

    def attach_stats(self):
        counts = self.stats.get("games", {})
        for item in self.items:
            versions = counts.get(item["id"])
            item["downloads"] = sum(versions.values()) if versions else None
        self.sort_actions["popular"].setEnabled(any(i["downloads"] is not None for i in self.items))

    def load_stats(self):
        """Адзін фонавы запыт для ўсіх гульняў. На памылцы застаюцца ранейшыя лічбы."""
        if self.catalog_src != catalog.CATALOG_URL or self.apps is not None or self.closing or self.stats_loading:
            return
        if not self.stats_timer.isActive():
            self.stats_timer.start(3_600_000)
        if self.stats.get("date") == downloads.today():
            return
        self.stats_loading = True

        def done(stats):
            self.stats_loading = False
            if self.closing or not stats:
                return
            self.stats = stats
            self.attach_stats()
            self.panel.show_downloads()
            if self.sort_mode == "popular":
                self.sort_by("popular")

        previous_date = self.stats.get("date", "")
        self.start(lambda log: games.fetch_stats(previous_date), done, lambda text, busy: done(None))

    def load_covers(self):
        """Вокладкі, якіх няма ў кэшы Steam і ў сваім кэшы, — з каталога ў фоне; па адной,
        не атрымалася — застаецца назва на падкладцы (без дыялогаў і журнала)."""
        want = [(i["id"], i["entry"]["cover"]) for i in self.items
                if i["entry"].get("cover") and not cover_path(i)]
        if not want or self.covers_loading:
            return
        self.covers_loading = True

        def work(log):
            got = []
            for gid, url in want:
                if self.closing:                            # акно зачынілі — выхад не чакае астатніх
                    break
                if catalog.fetch_cover(gid, url):
                    got.append(gid)
            return got

        def done(got):
            self.covers_loading = False
            for gid in got:
                t = self.tile(gid)
                if t:
                    t.item.pop("cover_path", None)
                    if not t.isHidden():
                        t.update_cover()
            self.news.update_covers()
            if self.selected in got:
                self.panel.update_cover()

        def failed(text, busy):
            self.covers_loading = False
        self.start(work, done, failed)

    def pick_folder(self):
        folder = QFileDialog.getExistingDirectory(self, "Папка гульні")
        if not folder:
            return
        found = games.match_folder(getattr(self, "cat", {}), folder)
        if not found:
            QMessageBox.warning(self, NAME, "У гэтай папцы не знайшлося гульні, для якой ёсць пераклад.\n"
                                "Пакажыце галоўную папку гульні — тую, дзе ляжыць яе exe.")
            return
        for gid in found:
            games.remember(gid, folder)
            self.log(f"Папка {folder} — {self.cat['games'][gid]['name']}")
        self.selected = found[0]
        self.load()

    # ------------------------------------------------------------ дзеянні
    def run_action(self, gid: str, what: str):
        if self.busy or not self.refresh_btn.isEnabled():
            return
        item = next(i for i in self.items if i["id"] == gid)
        e, row = item["entry"], item["row"]
        if what == "remove":
            q = f"Выдаліць пераклад {e['name']} і вярнуць арыгінальныя файлы гульні?"
        elif games.action(row) == "install" and e.get("replaces"):
            q = (f"{e['name']} {e['version']}: пераклад ставіцца замест мовы «{e['replaces']}» — "
                 f"пакуль ён усталяваны, гэтай мовы ў гульні не будзе.\n\nУсталяваць?")
        else:
            q = None                     # абнаўленне і «паставіць нанова» — без пытання
        if q and QMessageBox.question(self, NAME, q) != QMessageBox.Yes:
            return
        self.run_queue([(gid, what)])

    def update_all(self):
        if self.refresh_btn.isEnabled():
            self.run_queue([(i["id"], "install") for i in self.items if needs_update(i)])

    def run_queue(self, jobs: list[tuple[str, str]], auto: bool = False):
        """Усталёўкі і выдаленні па чарзе; падчас — паласа на картцы, кнопкі выключаныя.
        auto — аўтаабнаўленне пры запуску: памылка (гульня запушчаная) не спыняе чаргу і не
        адкрывае дыялог, а пішацца ў журнал і радок стану."""
        if not jobs or self.busy:
            return
        total = len(jobs)
        self.summary_bar.hide()
        self.journal.summary.setText("Апошнія 30 дзён")
        self.set_busy(True)
        done_names, failed_names = [], []
        if auto:
            self.log(f"Аўтаабнаўленне перакладаў: {len(jobs)}")

        def next_job():
            if not jobs:
                self.set_busy(False)
                self.update_counts()
                if auto:
                    summary = f"Аўтаабнаўленне · абноўлена {len(done_names)} з {total}"
                    if failed_names:
                        summary += f" · засталося {len(failed_names)}"
                    self.summary_label.setText(summary)
                    self.journal.summary.setText(summary)
                    if self.journal.isHidden():
                        self.summary_bar.show()
                        self.update_counts()
                if failed_names:
                    self.status.setText(f"Не абноўлена: {', '.join(failed_names)} — гл. журнал")
                elif done_names:
                    self.status.setText("Гатова: " + done_names[-1] if len(done_names) == 1
                                        else f"Гатова: абноўлена перакладаў — {len(done_names)}")
                return
            gid, what = jobs.pop(0)
            item = next(i for i in self.items if i["id"] == gid)
            e, row = item["entry"], item["row"]
            action = "remove" if what == "remove" else games.action(row) or "install"
            previous = (row.get("mark") or {}).get("version") or ""
            event = Event(gid, e["name"], action, old=str(previous),
                          version="" if what == "remove" else e["version"], build=str(row.get("buildid") or ""),
                          language="" if what == "remove" else (e.get("language_name") or ""))
            self.journal.begin(event)
            item["busy"] = "Праверка…"
            self.refresh_item(gid)
            self.log(f"— {e['name']}: {'выдаленне' if what == 'remove' else 'усталёўка'}")

            def finish(result, text=""):
                item.pop("busy", None)
                item.pop("percent", None)
                self.journal.finish(event, result, text)
                self.refresh_item(gid)

            def done(_):
                finish("ok")
                done_names.append(f"{e['name']} — пераклад выдалены." if what == "remove" else
                                  f"{e['name']} {e['version']}. У гульні выберыце мову «{e['language_name']}».")
                next_job()

            def failed(text, busy):
                finish("busy" if busy else "error", text)
                if auto:
                    self.log(text)
                    failed_names.append(e["name"])
                    next_job()
                    return
                jobs.clear()
                self.set_busy(False)
                self.update_counts()
                self.show_error(text, busy)

            def progress(stage, percent):
                event.stage = stage
                item["busy"] = stage + ("…" if percent is None else f" · {percent}%")
                item["percent"] = percent
                self.tile(gid).update_view()
                if self.selected == gid:
                    self.panel.pill.setText(item["busy"])
                self.status.setText(f"{total - len(jobs)}/{total} · {e['name']} · {item['busy']}")
                self.journal.stage(event, item["busy"])

            try:
                self.start_process(what, row, done, failed, progress)
            except OSError as exc:
                failed(str(exc), False)
        next_job()

    def start_process(self, what: str, row: dict, on_done, on_failed, on_progress):
        """Усталёўка і выдаленне — у асобным працэсе: UnityPy і сціск трымаюць GIL
        секундамі, і акно ў патоку таго ж працэсу «не адказвала» б; а падзенне рухавіка
        не кране лаўнчар. Журнал і вынік прыходзяць праз чаргу, акно правярае яе таймерам."""
        ctx = multiprocessing.get_context("spawn")
        q = ctx.Queue()
        proc = ctx.Process(target=work_process, args=(what, row, q), daemon=True)
        proc.start()
        timer = QTimer(self)

        def poll():
            while True:
                try:
                    kind, val = q.get_nowait()
                except queue.Empty:
                    break
                if kind == "log":
                    self.log(val)
                    continue
                if kind == "progress":
                    on_progress(*val)
                    continue
                timer.stop()
                proc.join(5)
                if kind == "done":
                    row.update(val)
                    on_done(val)
                else:
                    on_failed(val, kind == "busy")
                return
            if not proc.is_alive():
                timer.stop()
                on_failed(f"Працэс усталёўкі нечакана спыніўся (код {proc.exitcode}).", False)
        timer.timeout.connect(poll)
        timer.start(100)


def ping(q):
    from belloc import engines
    q.put(f"ok ({len(engines.ENGINES)} рухавікоў)")


def work_process(what: str, row: dict, q):
    """Цела асобнага працэсу: games.install / remove, журнал і вынік — у чаргу."""
    try:
        (games.install if what == "install" else games.remove)(
            row, lambda s: q.put(("log", s)), lambda stage, pct: q.put(("progress", (stage, pct))))
        q.put(("done", {"state": row["state"], "mark": row["mark"]}))
    except games.Busy as e:
        q.put(("busy", str(e)))
    except SystemExit as e:
        q.put(("error", str(e)))
    except Exception:
        q.put(("error", traceback.format_exc()))


def leave(w: Window, code: int, timeout: float) -> int:
    """Код выхаду пасля таго, як акно адпрацавала. QThread, знішчаны падчас працы, спыняе
    ўвесь працэс (qFatal, 0xC0000409) — так лаўнчар 0.6 не праходзіў самаправерку, пакуль
    у фоне спампоўваліся вокладкі. Таму фонавыя справы дачакаць; не скончыліся за timeout
    (павольная сетка, спампоўка лаўнчара) — выйсці адразу, не знішчаючы аб'ектаў Qt."""
    w.closing = True
    if w.wait_threads(timeout):
        return code
    for f in (sys.stdout, sys.stderr):
        if f:
            f.flush()
    os._exit(code)
    return code                             # толькі калі os._exit падменены (тэсты)


def selftest(out: str, catalog_src: str, apps: dict | None = None) -> int:
    """Праверка сабранага exe: усе рухавікі імпартуюцца, акно будуецца, каталог чытаецца.
    Вынік — out.txt і здымак акна out.png (exe без кансолі — друкаваць няма куды)."""
    import importlib
    from belloc import engines
    lines = []
    # пакет рухавіка разам з усім, што ён імпартуе (раскладка файлаў у рухавіках розная:
    # apply.py, adapter.py…), і функцыі, якія кліча лаўнчар
    for name, mod in engines.ENGINES.items():
        try:
            pkg = importlib.import_module(f"belloc.engines.{mod}")
            missing = [f for f in ("payload", "check_path", "apply", "restore", "installed")
                       if not callable(getattr(pkg, f, None))]
            lines.append(f"{name}: ПАМЫЛКА няма {', '.join(missing)}" if missing else f"{name}: ok")
        except Exception as e:
            lines.append(f"{name}: ПАМЫЛКА {type(e).__name__}: {e}")
    # бібліятэкі, якія рухавікі грузяць толькі падчас усталёўкі
    for lib in ("UnityPy", "cv2", "ooz", "Crypto.Cipher.AES", "Crypto.Signature.eddsa", "lz4.block", "numpy", "PIL.Image",
                "fontTools.ttLib", "etcpak", "texture2ddecoder"):
        try:
            importlib.import_module(lib)
            lines.append(f"{lib}: ok")
        except Exception as e:
            lines.append(f"{lib}: ПАМЫЛКА {type(e).__name__}: {e}")
    # дачынны працэс (усталёўка ідзе ў ім): у exe яго запускае сам exe праз freeze_support
    ctx = multiprocessing.get_context("spawn")
    q = ctx.Queue()
    proc = ctx.Process(target=ping, args=(q,), daemon=True)
    proc.start()
    try:
        lines.append(f"працэс усталёўкі: {q.get(timeout=60)}")
    except queue.Empty:
        lines.append("працэс усталёўкі: ПАМЫЛКА — не адказаў")
    proc.join(10)
    # каталог па кроках: fetch памылкі глытае, а тут трэба ведаць, чаму не загрузіўся
    try:
        data = catalog._get(catalog_src, 10, catalog.MAX_CATALOG)
        sig = catalog._get(catalog_src + catalog.SIG, 10, catalog.MAX_SIG)
        lines.append("подпіс каталога: " + ("ok" if catalog.verify(data, sig) else "ПАМЫЛКА — не сапраўдны"))
    except Exception as e:
        lines.append(f"подпіс каталога: ПАМЫЛКА {type(e).__name__}: {e}")
    app = QApplication.instance() or QApplication(sys.argv[:1])
    app.setStyle("Fusion")
    icon = QIcon(ICON)
    app.setWindowIcon(icon)
    lines.append("іконка: " + ("ok" if not icon.isNull() and icon.availableSizes() else f"ПАМЫЛКА — няма {ICON}"))
    w = Window(catalog_src, {} if apps is None else apps)
    w.auto_update.setChecked(False)          # самаправерка не змяняе файлы гульняў
    w.show_error = lambda text, busy=False: w.log(text)     # без мадальных акон: самаправерка не чакае клікаў
    w.resize(1000, 680)
    w.show()
    w.load()
    end = time.time() + 30
    while time.time() < end and not hasattr(w, "cat"):
        app.processEvents()
        time.sleep(0.05)
    app.processEvents()
    lines.append(f"каталог: {len(getattr(w, 'cat', {}).get('games', {}))} гульняў" if hasattr(w, "cat")
                 else "каталог: не загрузіўся")
    # вокладкі і інш. у фоне: не скончыліся — не памылка (сетка), выхад усё роўна чысты (leave)
    lines.append("фонавыя справы: " + ("ok" if w.wait_threads(60) else "не скончыліся за 60 с"))
    w.grab().save(out + ".png")
    with open(out + ".txt", "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")
    return leave(w, 0 if all("ПАМЫЛКА" not in x for x in lines) and hasattr(w, "cat") else 1, 0)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=f"{NAME} — {TITLE}")
    ap.add_argument("--catalog", default=catalog.CATALOG_URL)
    ap.add_argument("--selftest", metavar="OUT", help=argparse.SUPPRESS)
    args = ap.parse_args(argv)
    if args.selftest:
        return selftest(args.selftest, args.catalog)
    stub.set_app_id()
    app = QApplication(sys.argv[:1])
    app.setStyle("Fusion")
    app.setWindowIcon(QIcon(ICON))
    root = update.root_of()
    w = Window(args.catalog, root=root)
    if update.can_update(root) and sys.platform == "win32":
        update.make_shortcuts(os.path.join(root, update.STUB), w.log, repair=True)
    if w.restore_maximized:
        w.showMaximized()
    else:
        w.show()
    w.load()
    QTimer.singleShot(1500, lambda: update.mark_good(root, VERSION))   # акно паднялося — версія жывая
    return leave(w, app.exec(), 15)


if __name__ == "__main__":
    multiprocessing.freeze_support()        # exe: дачынны працэс усталёўкі запускае гэты ж exe
    sys.exit(main())
