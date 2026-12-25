"""Журнал па гульнях. На дыск і ў справаздачу трапляюць толькі палі падзей.
Тэхнічны тэкст з рухавікоў (шляхі, дыягностыка) застаецца ў памяці гэтага сеанса.
"""
from __future__ import annotations

import datetime as dt
import json
import os
from dataclasses import asdict, dataclass, field

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtWidgets import (QApplication, QFrame, QHBoxLayout, QLabel, QPlainTextEdit, QPushButton,
                               QScrollArea, QSizePolicy, QVBoxLayout, QWidget)

from belloc import catalog
from belloc.install import paths

import games

ACTIONS = {"install": "Усталёўка", "update": "Абнаўленне", "reinstall": "Пераўсталёўка",
           "remove": "Выдаленне", "launcher": "Абнаўленне лаўнчара", "catalog": "Загрузка каталога"}
RESULT = {"install": "Усталявана", "update": "Абноўлена", "reinstall": "Усталявана нанова",
          "remove": "Выдалена", "launcher": "Гатова да перазапуску", "catalog": "Каталог загружаны"}
PROBLEMS = {"busy": "Гульня запушчана", "error": "Памылка"}
DAYS = 30


@dataclass
class Event:
    gid: str
    name: str
    action: str
    old: str = ""
    version: str = ""
    build: str = ""
    language: str = ""
    result: str = "running"
    stage: str = "Праверка"
    stamp: str = field(default_factory=lambda: dt.datetime.now().isoformat(timespec="seconds"))
    unread: bool = False
    launcher: str = games.VERSION

    def __post_init__(self):
        if any(not isinstance(value, str) or len(value) > 512 for key, value in vars(self).items() if key != "unread"):
            raise ValueError
        if not paths.GAME_ID.fullmatch(self.gid) or self.action not in ACTIONS or type(self.unread) is not bool:
            raise ValueError
        if self.result not in ("running", "ok", *PROBLEMS):
            raise ValueError
        dt.datetime.fromisoformat(self.stamp)

    @property
    def versions(self):
        if self.old and self.version and self.old != self.version:
            return f"{self.old} → {self.version}"
        return self.version or self.old

    @property
    def title(self):
        if self.result == "running":
            return self.stage + "…"
        if self.result == "error":
            return "Памылка · " + self.stage
        return PROBLEMS.get(self.result, RESULT[self.action])

    def details(self):
        build = f" · Steam {self.build}" if self.build else ""
        return (f"{self.stamp.replace('T', ' ')} · belloc {self.launcher}{build}\n"
                f"{ACTIONS[self.action]} {self.versions} · {self.title}")


def journal_path():
    return os.path.join(os.path.dirname(games.settings_path()), "journal.json")


def recent(events):
    since = (dt.datetime.now() - dt.timedelta(days=DAYS)).isoformat()
    return [e for e in events if e.stamp >= since and e.result != "running"][:500]


def read_events():
    try:
        with open(journal_path(), encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError):
        return []
    events = []
    if isinstance(data, list):
        for row in data[:500]:
            try:
                events.append(Event(**row))
            except (TypeError, ValueError):
                continue
    return recent(events)


def label(text, style="sub", wrap=False):
    w = QLabel()
    w.setTextFormat(Qt.PlainText)
    w.setObjectName(style)
    w.setWordWrap(wrap)
    w.setText(text)
    return w


def button(text, style="journalAction"):
    w = QPushButton(text)
    w.setObjectName(style)
    w.setCursor(Qt.PointingHandCursor)
    return w


class Journal(QFrame):
    unread_changed = Signal(int)
    retry = Signal(object)

    def __init__(self):
        super().__init__()
        self.setObjectName("journal")
        self.setMinimumHeight(155)
        self.events = read_events()
        self.expanded = None
        self.busy = False
        self.raw = QPlainTextEdit()
        self.raw.setObjectName("log")
        self.raw.setReadOnly(True)
        self.raw.setMaximumBlockCount(3000)
        self.raw.setMinimumHeight(50)
        self.raw.hide()
        self.scroll = QScrollArea()
        self.scroll.setFrameShape(QFrame.NoFrame)
        self.scroll.setWidgetResizable(True)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.scroll.setMinimumHeight(50)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        top = QHBoxLayout()
        top.setContentsMargins(18, 5, 14, 5)
        top.setSpacing(15)
        top.addWidget(label("Журнал", "caption"))
        self.all_btn = button("Усе", "journalTab")
        self.problems = button("Патрабуюць увагі", "journalTab")
        for b in (self.all_btn, self.problems):
            b.setCheckable(True)
            top.addWidget(b)
        self.all_btn.clicked.connect(lambda: self.filter(False))
        self.problems.clicked.connect(lambda: self.filter(True))
        self.all_btn.setChecked(True)
        top.addStretch()
        self.tech = button("Тэхнічны журнал", "link")
        self.tech.setCheckable(True)
        self.tech.toggled.connect(self.technical)
        top.addWidget(self.tech)
        layout.addLayout(top)
        layout.addWidget(self.scroll, 1)
        layout.addWidget(self.raw, 1)
        bottom = QHBoxLayout()
        bottom.setContentsMargins(18, 4, 14, 6)
        self.summary = label("Апошнія 30 дзён")
        bottom.addWidget(self.summary, 1)
        self.copy_btn = button("Скапіяваць справаздачу")
        self.copy_btn.setToolTip("Версіі і вынікі без асабістых шляхоў і тэхнічнага тэксту")
        self.copy_btn.clicked.connect(self.copy)
        bottom.addWidget(self.copy_btn)
        layout.addLayout(bottom)
        self.hide()

    def groups(self):
        grouped = {}
        for e in self.events:
            grouped.setdefault(e.gid, []).append(e)
        return sorted(grouped.values(), key=lambda g: 0 if g[0].result == "running" else
                      1 if g[0].result in PROBLEMS else 2)

    def unread(self):
        return sum(group[0].unread for group in self.groups())

    def save(self):
        try:
            games.save_json(journal_path(), [asdict(e) for e in recent(self.events)])
        except OSError as exc:
            self.raw.appendPlainText(f"Журнал не захаваны: {exc}")
        self.unread_changed.emit(self.unread())

    def open(self, show):
        self.setVisible(show)
        if show:
            if self.unread():
                for e in self.events:
                    e.unread = False
                self.save()
            self.filter(False)

    def filter(self, problems):
        self.problems.setChecked(problems)
        self.all_btn.setChecked(not problems)
        self.tech.setChecked(False)
        self.expanded = None
        self.render()

    def technical(self, show):
        self.scroll.setVisible(not show)
        self.raw.setVisible(show)
        self.tech.setText("Да гульняў" if show else "Тэхнічны журнал")
        if show:
            self.raw.verticalScrollBar().setValue(self.raw.verticalScrollBar().maximum())

    def begin(self, e):
        self.events.insert(0, e)
        self.expanded = e.gid
        if not self.isHidden():
            self.render()

    def finish(self, e, result, text=""):
        e.result = result
        e.unread = result in PROBLEMS and self.isHidden()
        if text:
            e.error = text.strip().splitlines()[-1][:500] if text.strip() else ""
        self.events = [x for x in self.events if x.result == "running"] + recent(self.events)
        if result in PROBLEMS:
            self.expanded = e.gid
        if not self.isHidden():
            self.render()
        self.save()

    def stage(self, e, text):
        if not self.isHidden() and self.labels.get(e.gid):
            self.labels[e.gid].setText(text)

    def toggle(self, gid):
        self.expanded = "" if self.expanded == gid else gid
        self.render(keep_scroll=True)

    def visible_groups(self):
        return [g for g in self.groups() if not self.problems.isChecked() or g[0].result in PROBLEMS]

    def render(self, keep_scroll=False):
        pos = self.scroll.verticalScrollBar().value() if keep_scroll else 0
        body = QWidget()
        body.setObjectName("events")
        rows = QVBoxLayout(body)
        rows.setContentsMargins(0, 0, 0, 0)
        rows.setSpacing(0)
        self.labels = {}
        groups = self.groups()
        failed = [g[0] for g in groups if g[0].result in PROBLEMS]
        self.all_btn.setText(f"Усе  {len(groups)}")
        self.problems.setText(f"Патрабуюць увагі  {len(failed)}")
        visible = self.visible_groups()
        self.copy_btn.setEnabled(bool(visible))
        if not visible:
            text = "Усё ў парадку" if groups else "Тут з’явяцца вынікі ўсталёўкі і абнаўленняў"
            rows.addWidget(label(text), 1, Qt.AlignCenter)
        if self.expanded is None and failed:
            self.expanded = failed[0].gid
        for group in visible:
            self.add_row(rows, group)
        rows.addStretch()
        old = self.scroll.takeWidget()
        if old is not None:
            old.deleteLater()
        self.scroll.setWidget(body)
        self.scroll.verticalScrollBar().setValue(pos)

    def add_row(self, rows, group):
        e = group[0]
        problem = e.result in PROBLEMS
        style = "warn" if problem else "done" if e.result == "ok" else "active"
        expanded = self.expanded == e.gid
        head = button("", "event")
        head.setCheckable(True)
        head.setChecked(expanded)
        head.setAccessibleName(f"{e.name} {e.versions} · {e.title}")
        head.clicked.connect(lambda: self.toggle(e.gid))
        line = QHBoxLayout(head)
        line.setContentsMargins(18, 6, 20, 6)
        line.setSpacing(12)
        symbol = label("!" if problem else "✓" if e.result == "ok" else "…", style)
        symbol.setAlignment(Qt.AlignCenter)
        symbol.setFixedSize(22, 22)
        symbol.setProperty("circle", True)
        line.addWidget(symbol)
        text = QVBoxLayout()
        text.setSpacing(1)
        title = QHBoxLayout()
        title.setSpacing(10)
        name = label(e.name, "eventName")
        name.setSizePolicy(QSizePolicy.Maximum, QSizePolicy.Preferred)
        title.addWidget(name)
        title.addWidget(label(e.versions))
        title.addStretch()
        text.addLayout(title)
        status = e.title
        if (e.result == "ok" and len(group) > 1 and group[1].result in PROBLEMS
                and group[1].action == e.action and group[1].version == e.version):
            status += " пасля паўторнай спробы"
        self.labels[e.gid] = label(status, style)
        text.addWidget(self.labels[e.gid])
        line.addLayout(text, 1)
        stamp = dt.datetime.fromisoformat(e.stamp)
        line.addWidget(label(stamp.strftime("%H:%M" if stamp.date() == dt.date.today() else "%d.%m · %H:%M")))
        line.addWidget(label("▴" if expanded else "▾"))
        for child in head.findChildren(QLabel):
            child.setAttribute(Qt.WA_TransparentForMouseEvents)
        head.setFixedHeight(max(54, line.sizeHint().height()))
        rows.addWidget(head)
        if not expanded:
            return
        box = QWidget()
        details = QVBoxLayout(box)
        details.setContentsMargins(52, 2, 20, 12)
        details.setSpacing(7)
        hint = ""
        if e.result == "busy":
            hint = "Зачыніце гульню і паспрабуйце яшчэ раз."
        elif e.result == "error":
            hint = getattr(e, "error", "") or "Папярэдняя спроба скончылася памылкай."
        elif e.result == "ok" and e.language:
            hint = f"У наладах гульні выберыце мову «{e.language}»."
        if hint:
            details.addWidget(label(hint, "hint", True))
        actions = QHBoxLayout()
        if problem and e.action not in ("launcher", "catalog"):
            retry = button("Паўтарыць", "retry")
            retry.setEnabled(not self.busy)
            retry.clicked.connect(lambda: self.retry.emit(e))
            actions.addWidget(retry)
        info = button("Тэхнічныя дэталі")
        info.setCheckable(True)
        actions.addWidget(info)
        actions.addStretch()
        details.addLayout(actions)
        extra = label("\n\n".join(x.details() for x in group), "sub", True)
        extra.setTextInteractionFlags(Qt.TextSelectableByMouse)
        extra.hide()
        info.toggled.connect(extra.setVisible)
        details.addWidget(extra)
        rows.addWidget(box)

    def copy(self):
        lines = [f"belloc {games.VERSION}"]
        for group in self.visible_groups():
            lines.append(group[0].name)
            lines.extend(e.details() for e in group)
        QApplication.clipboard().setText("\n".join(lines))
        self.copy_btn.setText("Скапіявана")
        QTimer.singleShot(1800, self.copy_btn, lambda: self.copy_btn.setText("Скапіяваць справаздачу"))
