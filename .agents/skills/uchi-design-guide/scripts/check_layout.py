"""Сверить геометрию пар «подпись + экран» из JSON на stdin. Без сети и записи."""

import json
import math
import sys


def number(x):
    return type(x) in (int, float) and math.isfinite(x)


def size(value):
    return (isinstance(value, list) and len(value) == 2
            and all(number(x) and x > 0 for x in value))


def inspect_pairs(rows):
    if not isinstance(rows, list) or not rows:
        raise ValueError("Нужен непустой список экранов")
    results = []
    for i, row in enumerate(rows, 1):
        if not isinstance(row, dict) or not {"own", "previous", "base", "actual"} <= row.keys():
            raise ValueError(f"Строка {i} — нужны own, previous, base, actual")
        own, previous = row["own"], row["previous"]
        base, actual = row["base"], row["actual"]
        if not number(own) or (previous is not None and not number(previous)):
            raise ValueError(f"Строка {i} — проверьте размеры зазоров")
        if not size(base) or not size(actual):
            raise ValueError(f"Строка {i} — задайте положительные ширину и высоту")
        issues = []
        if own < 0 or (previous is not None and previous < 0):
            issues.append("overlap")
        if previous is not None and (previous <= own or previous < 2 * own):
            issues.append("proximity")
        if any(abs(a - b) > 0.5 for a, b in zip(actual, base)):
            issues.append("window")
        spacing = not 16 <= own <= 24 or (previous is not None and previous < 64)
        if issues or spacing:
            results.append({"row": i, "issues": issues, "review_spacing": spacing})
    return results


def main():
    try:
        rows = json.load(sys.stdin)
        results = inspect_pairs(rows)
    except (ValueError, OverflowError) as exc:
        print(f"Ошибка данных. {exc}", file=sys.stderr)
        return 2
    print(json.dumps({"checked": len(rows), "review": results}, ensure_ascii=False))
    return int(any(r["issues"] for r in results))


if __name__ == "__main__":
    raise SystemExit(main())
