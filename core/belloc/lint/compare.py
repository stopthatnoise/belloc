"""Лакальны агляд слоў, якія звычайна прапускае лінтэр праз асновы гласарыя."""

import json
from pathlib import Path

from . import word_excerpts, word_groups


def compare(segs, be_dict, ru_dict, allow, enabled, wordlist):
    counts = {name: {"normal": 0, "strict": 0, "extra": 0}
              for name in ("spell", "names", "ruwords") if name in enabled}
    extra = []
    affected = set()
    # Аснова супадае адразу з усімі варыянтамі рэгістра. Таму дастаткова
    # аднаго праходу Hunspell без асноў і падзелу ўжо правераных формаў.
    for check, variants in word_groups(segs, be_dict, ru_dict, allow, enabled, wordlist,
                                       include_glossary=False):
        counts[check]["strict"] += 1
        word = next(iter(variants)).lower()
        stem = allow.matching_stem(word)
        if not stem:
            counts[check]["normal"] += 1
            continue
        counts[check]["extra"] += 1
        rows = {}
        for variant, locations in variants.items():
            for seg in locations:
                key = (seg.file, seg.key)
                if key not in rows:
                    rows[key] = {"table": seg.file, "key": seg.key,
                                 "context": word_excerpts(seg, variant)[0]}
        affected.update(rows)
        extra.append({"check": check, "word": word, "variants": list(variants),
                      "stem": stem, "terms": sorted(allow.glossary_stems[stem]),
                      "rows": [rows[k] for k in sorted(rows)]})
    return {"segments": len(segs), "affected": len(affected), "counts": counts,
            "stems": len(allow.glossary_stems), "manual": len(allow.exact),
            "prefixes": len(allow.prefixes), "extra": extra}


def report(segs, args, allow, enabled, wordlist):
    data = compare(segs, args.be_dict, args.ru_dict, allow, enabled, wordlist)
    lines = ["# Параўнальная слоўнікавая праверка", "",
             f"Праверана радкоў — {len(segs)}. Дадатковых формаў — {len(data['extra'])}. "
             f"Радкоў з імі — {data['affected']}.", "",
             f"Асноў гласарыя — {data['stems']}. У абедзвюх праверках захавалі ручныя "
             f"выключэнні (дакладных формаў — {data['manual']}, прэфіксаў — {data['prefixes']}).",
             "Формы патрабуюць вычыткі. Для кожнай паказана самая доўгая адпаведная "
             "аснова і адзін прыклад. У JSON ёсць усе закранутыя ключы.", ""]
    if not args.ru_dict:
        lines += ["Без рускага слоўніка праверку ruwords прапусцілі.", ""]
    lines += ["| Праверка | Звычайна | Без асноў | Дадаткова |", "|---|---:|---:|---:|"]
    for name, count in data["counts"].items():
        lines.append(f"| {name} | {count['normal']} | {count['strict']} | {count['extra']} |")
    totals = [sum(count[k] for count in data["counts"].values()) for k in ("normal", "strict", "extra")]
    lines.append(f"| Разам | {totals[0]} | {totals[1]} | {totals[2]} |")
    print("\n".join(lines))
    for name in data["counts"]:
        items = [item for item in data["extra"] if item["check"] == name]
        if not items:
            continue
        lines += ["", f"## {name}", ""]
        for i, item in enumerate(items):
            rows = item["rows"]
            example = rows[0]
            title = (f"«{item['word']}» — аснова «{item['stem']}», радкоў {len(rows)}"
                     f" · {example['table']}/{example['key']}")
            if i < args.max_print:
                print(f"{name} · {title}")
            # Водступ пакідае разметку гульні і ключы звычайным тэкстам.
            lines += [f"- **{item['word']}** · аснова **{item['stem']}** · радкоў {len(rows)}", ""]
            for value in (f"Гласарый — {', '.join(item['terms'])}",
                          f"{example['table']}/{example['key']}", example["context"]):
                lines.extend("      " + line for line in value.splitlines())
            lines.append("")
    if args.report:
        path = Path(args.report)
        path.write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")
        with path.with_suffix(".json").open("w", encoding="utf-8", newline="\n") as out:
            json.dump(data, out, ensure_ascii=False, indent=2)
            out.write("\n")
        print(f"Даклад — {path}\nУсе ключы — {path.with_suffix('.json')}")
    return 0
