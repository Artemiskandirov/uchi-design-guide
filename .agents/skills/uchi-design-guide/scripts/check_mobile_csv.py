"""Проверка структуры готовой разметки. Читает локальный CSV, без сети и записи."""
import argparse
import csv
from pathlib import Path
import re
from urllib.parse import parse_qs, urlsplit

HEADER = (
    "№", "Название события", "Тип ивента", "Тип фичи", "Свойство",
    "Значения свойства", "Описание свойства", "Android: Установлено?",
    "Android: Протестировано?", "iOS: Установлено?", "iOS: Протестировано?",
    "iOS: Учтено?", "Ссылка на точку в Figma",
)
PROPS = ("full_url", "event_info", "event_type", "cd1", "cd2", "cd3")


def check_link(url):
    parts = urlsplit(url)
    ids = parse_qs(parts.query, keep_blank_values=True).get("node-id", [])
    if (parts.scheme != "https" or parts.netloc not in ("figma.com", "www.figma.com")
            or not re.match(r"^/(?:design|file)/[a-zA-Z0-9_-]+(?:/|$)", parts.path)
            or len(ids) != 1 or re.fullmatch(r"I?\d+[:-]\d+(?:;I?\d+[:-]\d+)*", ids[0]) is None):
        raise ValueError("нужна прямая ссылка на узел Figma с node-id")
    return parts.path.split("/")[2], ids[0].replace("-", ":")


def check(stream):
    reader = csv.reader(stream, strict=True)
    if tuple(next(reader, [])) != HEADER:
        raise ValueError("проверьте заголовки и разделитель")
    seen_numbers, seen_events = set(), set()
    count = 0
    for count, row in enumerate(reader, start=1):
        index = (count - 1) % len(PROPS)
        label = f"Строка {reader.line_num}"
        if len(row) != len(HEADER):
            raise ValueError(f"{label} — требуется {len(HEADER)} полей")
        if any(field.lstrip().startswith(("=", "+", "-", "@")) for field in row):
            raise ValueError(f"{label} — проверьте ячейку с признаками формулы")
        if row[4] != PROPS[index]:
            raise ValueError(f"{label} — ожидалось свойство {PROPS[index]}")
        if not all(v.strip() for v in row[:4]) or not re.fullmatch(r"[1-9]\d*", row[0]):
            raise ValueError(f"{label} — проверьте номер, название, тип и фичу")
        common = row[:4] + row[7:]
        if index == 0:
            if row[0] in seen_numbers:
                raise ValueError(f"{label} — повтор номера события")
            seen_numbers.add(row[0])
            expected = common
            point = check_link(row[-1])
            values = []
            if "://" in row[5]:
                raise ValueError(f"{label} — в full_url нужно техническое имя экрана")
        elif common != expected:
            raise ValueError(f"{label} — расходятся поля события, ссылка или статусы")
        value, meaning = row[5].strip(), row[6].strip()
        if (index < 3 and not value) or bool(value) != bool(meaning):
            raise ValueError(f"{label} — проверьте значение и его описание")
        values.append(value)
        if index == len(PROPS) - 1:
            if values[1] == "screenview" and values[2] != "<<referrer>>":
                raise ValueError(f"{label} — для обычного screenview нужен <<referrer>>")
            key = point, tuple(values)
            if key in seen_events:
                raise ValueError(f"{label} — проверьте возможный дубль для этой точки")
            seen_events.add(key)
    if not count or count % len(PROPS):
        raise ValueError("нет событий или последний блок неполный")
    return len(seen_numbers)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("path", type=Path)
    args = parser.parse_args()
    try:
        with args.path.open("r", encoding="utf-8-sig", newline="") as source:
            total = check(source)
    except (OSError, ValueError, csv.Error) as exc:
        parser.exit(1, f"Ошибка проверки. {exc}\n")
    print(f"Структура проверена. Событий {total}. Адреса проверены только по формату.")


if __name__ == "__main__":
    main()
