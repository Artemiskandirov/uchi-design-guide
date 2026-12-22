"""Сверить независимый план блоков с фактическими источниками и проверками.

JSON на stdin. Содержимое снимков, применимость проверок и согласование
исключений проверяет человек или агент. Здесь сверяются их явные результаты.
Без сети и записи. В отчёт попадают номера строк, но не ключи и тексты.
"""

from collections import Counter, defaultdict
import json
import sys


CHECKS = {"reference", "assets", "long_text", "width", "repeats", "bindings", "flow"}


def text(value):
    return isinstance(value, str) and bool(value.strip())


def validate_item(item):
    checks = item.get("checks")
    if (not isinstance(checks, list) or any(not text(c) or c not in CHECKS for c in checks)
            or len(set(checks)) != len(checks)):
        raise ValueError("В plan.checks нужен список применимых проверок без повторов")
    if item.get("search") not in (None, "unknown", "ambiguous", "found", "none"):
        raise ValueError("Неизвестный результат поиска")
    if item.get("component") is not None and not text(item["component"]):
        raise ValueError("В component нужен непустой ключ")
    if item.get("search") == "none" and item.get("component") is not None:
        raise ValueError("Указан компонент при отсутствии подходящего компонента")
    if "exception" in item:
        ex = item["exception"]
        if (item.get("search") != "found" or not isinstance(ex, dict) or "root" not in ex
                or (ex["root"] is not None and not text(ex["root"])) or not text(ex.get("approval"))):
            raise ValueError("Для исключения нужны найденный компонент, точная замена и согласование")


def validate_row(row):
    for field in ("id", "key", "root"):
        if row.get(field) is not None and not text(row[field]):
            raise ValueError(f"В actual.{field} нужна непустая строка или null")
    checks = row.get("checks", {})
    if not isinstance(checks, dict) or any(
            k not in CHECKS or (v is not None and not isinstance(v, bool)) for k, v in checks.items()):
        raise ValueError("В actual.checks нужны известные проверки со значениями true, false или null")


def check_block(item, row, ids):
    errors, unknown = [], []
    if row.get("id") is None:
        unknown.append("missing_id")
    elif ids[row["id"].strip()] > 1:
        errors.append("duplicate_id")

    # Нет поля root — связь не проверена. Явный null — нет целого экземпляра ДС.
    search = item.get("search")
    if "root" not in row:
        unknown.append("unknown_root")
    if search == "found":
        if not item.get("component"):
            unknown.append("missing_component")
        elif "root" in row and row["root"] != item["component"]:
            if "exception" not in item or item["exception"]["root"] != row["root"]:
                errors.append("component_mismatch")
    elif search == "none":
        if not text(item.get("reason")):
            unknown.append("missing_reason")
        if row.get("root") is not None:
            errors.append("search_conflict")
    else:
        unknown.append("ambiguous_search" if search == "ambiguous" else "unknown_search")

    checks = row.get("checks", {})
    # Явно обнаруженную проблему нельзя потерять из-за неполного плана.
    for name in dict.fromkeys([*item["checks"], *checks]):
        if checks.get(name) is None:
            unknown.append("unknown_" + name)
        elif not checks[name]:
            errors.append(name)
    if errors:
        return "failed", errors + unknown
    if unknown:
        return "unchecked", unknown
    return "passed", []


def inspect_rebuild(data):
    if not isinstance(data, dict):
        raise ValueError("Нужен объект с планом и замерами")
    plan, actual = data.get("plan"), data.get("actual")
    if not isinstance(plan, list) or not plan or not isinstance(actual, list):
        raise ValueError("Нужен непустой список plan и список actual")

    planned = {}
    for item in plan:
        if not isinstance(item, dict) or not text(item.get("key")):
            raise ValueError("У каждого блока плана должен быть ключ")
        key = item["key"].strip()
        if key in planned:
            raise ValueError("Ключ блока в плане повторяется")
        validate_item(item)
        planned[key] = item

    matches, ids = defaultdict(list), Counter()
    extras = []
    for j, row in enumerate(actual, 1):
        if not isinstance(row, dict):
            raise ValueError("Каждый замер должен быть объектом")
        validate_row(row)
        key = (row.get("key") or "").strip()
        if row.get("id") is not None:
            ids[row["id"].strip()] += 1
        if key in planned:
            matches[key].append(j)
        else:
            extras.append((j, "unexpected" if key else "unidentified"))

    review = []
    counts = {"passed": 0, "failed": 0, "unchecked": 0, "missing": 0}
    for i, (key, item) in enumerate(planned.items(), 1):
        indices = matches[key]
        if not indices:
            status, issues = "missing", ["not_found"]
        elif len(indices) > 1:
            status, issues = "failed", ["duplicate_key"]
        else:
            status, issues = check_block(item, actual[indices[0] - 1], ids)
        counts[status] += 1
        if issues:
            review.append({"plan": i, "actual": indices, "status": status, "issues": issues})

    for j, reason in extras:
        review.append({"plan": None, "actual": [j], "status": "extra", "issues": [reason]})
    summary = {"planned": len(plan), "candidates": len(actual),
               "found": len(plan) - counts["missing"], "checked": counts["passed"] + counts["failed"],
               **counts, "extra": len(extras)}
    return {"scope": "rebuild", "summary": summary, "review": review}


def main():
    try:
        result = inspect_rebuild(json.load(sys.stdin))
    except (ValueError, OverflowError, RecursionError) as exc:
        print(f"Ошибка входных данных. {exc}", file=sys.stderr)
        return 2
    print(json.dumps(result, ensure_ascii=False))
    return int(bool(result["review"]))


if __name__ == "__main__":
    raise SystemExit(main())
