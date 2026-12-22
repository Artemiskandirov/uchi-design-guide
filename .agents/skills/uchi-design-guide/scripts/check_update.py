"""Сравнить версию скилла с опубликованным VERSION. Без установки и записи на диск."""

import json
from pathlib import Path
import re
import socket
from urllib.error import URLError
from urllib.request import Request, urlopen
from http.client import HTTPException

BASE = "https://github.com/Artemiskandirov/uchi-design-guide/releases"
LATEST = BASE + "/latest/download/VERSION"
LOCAL = Path(__file__).resolve().parents[1] / "VERSION"
NUMBER = r"(?:0|[1-9][0-9]{0,8})"
PATTERN = re.compile(rf"{NUMBER}\.{NUMBER}\.{NUMBER}")


def version(text):
    value = text.strip()
    if PATTERN.fullmatch(value) is None:
        raise ValueError("Ожидается версия X.Y.Z")
    return tuple(map(int, value.split(".")))


def fetch():
    """Повторить только запрос, прерванный по таймауту, не более одного раза."""
    try:
        return _fetch_once(timeout=5)
    except (TimeoutError, socket.timeout, URLError) as exc:
        if not isinstance(getattr(exc, "reason", exc), (TimeoutError, socket.timeout)):
            raise
    return _fetch_once(timeout=12)


def _fetch_once(timeout):
    request = Request(LATEST, headers={"User-Agent": "uchi-design-guide-version", "Accept": "*/*"})
    with urlopen(request, timeout=timeout) as response:
        data = response.read(65)
        if len(data) > 64 or response.status != 200:
            raise ValueError("Некорректный ответ")
    return data.decode("ascii").strip()


def check(path=LOCAL, read_remote=fetch):
    result = {"status": "unavailable", "installed": None, "latest": None}
    try:
        current = path.read_text(encoding="ascii").strip()
        local = version(current)
        result["installed"] = current
        release = read_remote().strip()
        remote = version(release)
    except (OSError, URLError, HTTPException, ValueError):
        return result
    result["latest"] = release
    if local < remote:
        result.update(status="update_available", release=BASE + "/tag/v" + release)
    elif local > remote:
        result["status"] = "ahead"
    else:
        result["status"] = "current"
    return result


if __name__ == "__main__":
    print(json.dumps(check(), ensure_ascii=False))
