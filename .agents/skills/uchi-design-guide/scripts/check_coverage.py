"""Сопоставить план с замерами из JSON на stdin. Без сети и записи.

Проверяем только переданный перечень и геометрию. Содержание экранов,
источники компонентов и полноту выгрузки из Figma проверяют отдельно.
В отчёте используются номера строк (с единицы), без названий или ссылок.
"""

from collections import Counter, defaultdict
import json
import sys

if __name__ == "__main__":
    sys.dont_write_bytecode = True

if __package__:
    from . import check_layout as layout
else:
    import check_layout as layout


def token(value, field):
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"В поле {field} нужна непустая строка")
    return value.strip()


def valid_size(value, field):
    if value is not None and not layout.size(value):
        raise ValueError(f"В поле {field} нужны положительные ширина и высота")


def check_screen(item, row, repeated_ids):
    """Известная ошибка важнее неполноты, но в отчёт попадут обе причины."""
    errors, unknown = [], []
    identity = row.get("id")
    if identity is None:
        unknown.append("missing_id")
    elif identity.strip() in repeated_ids:
        errors.append("duplicate_id")

    base, actual = item.get("base"), row.get("actual")
    if base is None:
        unknown.append("missing_base")
    if actual is None:
        unknown.append("missing_size")
    if base and actual and any(abs(a - b) > 0.5 for a, b in zip(base, actual)):
        errors.append("window")

    if item.get("caption_required", True):
        for field in ("caption", "grouped"):
            value = row.get(field)
            if value is None:
                unknown.append("unknown_" + field)
            elif not isinstance(value, bool):
                raise ValueError(f"В поле {field} нужен логический признак")
            elif not value:
                errors.append("missing_" + field)
        # Без подписи нет пары для проверки интервалов.
        if row.get("caption") is True:
            if row.get("own") is None or "previous" not in row:
                unknown.append("missing_spacing")
            elif base and actual:
                pair = {"base": base, "actual": actual, "own": row["own"],
                        "previous": row["previous"]}
                for result in layout.inspect_pairs([pair]):
                    errors.extend(code for code in result["issues"] if code not in errors)
                    if result["review_spacing"]:
                        unknown.append("review_spacing")
    if errors:
        return "failed", errors + unknown
    if unknown:
        return "unchecked", unknown
    return "passed", []


def inspect_coverage(data):
    """Ключ плана задают до сборки. Он не вычисляется из размера фрейма."""
    if not isinstance(data, dict):
        raise ValueError("Нужен объект с планом и замерами")
    plan, actual = data.get("plan"), data.get("actual")
    if not isinstance(plan, list) or not plan or not isinstance(actual, list):
        raise ValueError("Нужен непустой список plan и список actual")

    planned = {}
    for i, item in enumerate(plan, 1):
        if not isinstance(item, dict):
            raise ValueError(f"Пункт плана {i} должен быть объектом")
        key = token(item.get("key"), "plan.key")
        if key in planned:
            raise ValueError(f"Ключ плана повторяется в строке {i}")
        valid_size(item.get("base"), "base")
        if not isinstance(item.get("caption_required", True), bool):
            raise ValueError("В поле caption_required нужен логический признак")
        planned[key] = item

    matches, ids = defaultdict(list), Counter()
    extras = []
    for j, row in enumerate(actual, 1):
        if not isinstance(row, dict):
            raise ValueError(f"Замер {j} должен быть объектом")
        key = row.get("key")
        if key is not None:
            key = token(key, "actual.key")
        if row.get("id") is not None:
            ids[token(row["id"], "id")] += 1
        valid_size(row.get("actual"), "actual")
        if key in planned:
            matches[key].append(j)
        else:
            extras.append((j, "unidentified" if key is None else "unexpected"))

    repeated = {identity for identity, n in ids.items() if n > 1}
    review = []
    counts = {"passed": 0, "failed": 0, "unchecked": 0, "missing": 0}
    for i, (key, item) in enumerate(planned.items(), 1):
        indices = matches[key]
        if not indices:
            status, issues = "missing", ["not_found"]
        elif len(indices) > 1:
            status, issues = "failed", ["duplicate_key"]
        else:
            status, issues = check_screen(item, actual[indices[0] - 1], repeated)
        counts[status] += 1
        if issues:
            review.append({"plan": i, "actual": indices, "status": status, "issues": issues})

    for j, reason in extras:
        review.append({"plan": None, "actual": [j], "status": "extra", "issues": [reason]})

    summary = {"planned": len(plan), "candidates": len(actual),
               "found": len(plan) - counts["missing"],
               "checked": counts["passed"] + counts["failed"],
               **counts, "extra": len(extras)}
    return {"scope": "coverage_and_geometry", "summary": summary, "review": review}


def main():
    try:
        result = inspect_coverage(json.load(sys.stdin))
    except (ValueError, OverflowError, RecursionError) as exc:
        print(f"Ошибка входных данных. {exc}", file=sys.stderr)
        return 2
    print(json.dumps(result, ensure_ascii=False))
    return int(bool(result["review"]))


if __name__ == "__main__":
    raise SystemExit(main())
