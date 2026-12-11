# Маё мястэчка Моталь — беларускі пераклад

Пераклад успамінаў **Хаіма Чамярынскага** (חיים צ׳מרינסקי, 1862–1917) «עיירתי מוטילי» пра мястэчка
Моталь на Палессі ў сярэдзіне XIX стагоддзя. Першае выданне — зборнік «Рэшумот», т. 2,
Тэль-Авіў, 1927, с. 3–124; прадмова рэдактара Альтэра Друянава (1870–1938).
Агульныя правілы — [AGENTS.md](../../AGENTS.md) і [docs/new-book.md](../../docs/new-book.md); стыль —
[STYLE.md](STYLE.md); імёны і тэрміны — [glossary.json](glossary.json); ацэнка і ход перакладу —
[RESEARCH.md](RESEARCH.md); заданне агентам — [AGENT_BRIEF.md](AGENT_BRIEF.md).

> Нейрапераклад: тэкст перакладзены моўнай мадэллю, чалавекам цалкам не вычытаны.
> Нейрапераклад: мадэль Claude Opus 5.5 (Anthropic).

## Правы

Аўтар памёр у 1917 годзе, рэдактар — у 1938-м: арыгінал у грамадскім набытку. Партрэт аўтара на
вокладцы ўзяты з таго ж выдання 1927 года (`images/portrait.jpg`). Пераклад — CC BY-SA 4.0
([../../games/LICENSE.md](../../games/LICENSE.md)).

## Арыгінал

Скан выдання 1927 года — бібліятэка Туро «Zikaron»: <https://www.zikaron.tourolib.org/motele>,
поўны PDF — <https://www.zikaron.tourolib.org/pdf/270>. Захоўваецца толькі ў `local/`.

| | |
|---|---|
| файл | `local/books/tshemerinsky-motele/original/motele.pdf` |
| SHA-256 | `ba094fd9b7614124a53b29fb25802dccc6274c64b0bcfa625342ce5b6c569eaf` |
| часткі | `ch01` — прадмова, `ch02`–`ch04` — часткі першая–трэцяя |

## Праца з перакладам

`extract` сам спампуе PDF з `original_url` у book.json і праверыць SHA-256:

```bash
python -X utf8 -m belloc book extract tshemerinsky-motele
python -X utf8 -m belloc book check tshemerinsky-motele
python -X utf8 -m belloc book build --epubcheck tshemerinsky-motele   # MD, EPUB, PDF у local/books/…/build/
```

Пасля `extract` тэкст скана правіўся (зліты абзацы, разарваныя пераносам старонкі; знятыя калантытулы;
лічэбнікі раздзелаў і асобныя зноскі — RESEARCH.md). Скрыпты для гэтага больш не патрэбныя: `extract`
зводзіць свежы арыгінал з перакладам па хэшах (docs/new-book.md, крок 2) — усе 989 блокаў сыходзяцца,
`check` без памылак (праверана 2026-12-10). Сабраць кнігу без арыгінала (праверка пар прапускаецца):

```bash
python -X utf8 -m belloc book build --draft tshemerinsky-motele
```
