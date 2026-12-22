"""Собрать два архива из одного дерева исходников. Только стандартная библиотека."""

from hashlib import sha256
import json
from pathlib import Path
import re
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo


ROOT = Path(__file__).resolve().parents[1]
NAME = "uchi-design-guide"
SKILL = ROOT / ".agents" / "skills" / NAME
FILES = (
    "SKILL.md", "VERSION", "agents/openai.yaml", "assets/icon.svg",
    "scripts/check_mobile_csv.py", "scripts/check_update.py", "scripts/check_layout.py",
    "scripts/check_coverage.py", "scripts/check_scenario.py", "references/scenario.md",
    "scripts/collect_layout.js",
    "scripts/check_rebuild.py", "scripts/collect_bindings.js", "references/rebuild.md",
)
PLUGIN = "uchi-design-plugin.zip"
STANDALONE = NAME + ".zip"


def sources():
    entries = {}
    for file in sorted(SKILL.rglob("*")):
        relative = file.relative_to(SKILL)
        if file.is_symlink():
            raise ValueError(f"Символьная ссылка: {relative}")
        if "__pycache__" in relative.parts or file.name == ".DS_Store" or file.is_dir():
            continue
        key = relative.as_posix()
        if key not in FILES and not re.fullmatch(r"references/[a-z][a-z0-9-]*\.md", key):
            raise ValueError(f"Неизвестный файл скилла: {key}")
        entries[key] = file.read_bytes()
    for key in FILES:
        if not entries.get(key):
            raise ValueError(f"Нет обязательного файла: {key}")
    return entries


def manifests(version):
    meta = {
        "name": "uchi-design",
        "version": version,
        "description": "Проектирование, проверка и передача макетов Учи.ру в Figma.",
    }
    ui = {
        "displayName": "Учи.ру · Макеты и прототипы",
        "shortDescription": "Сценарии, пересборка по UI-киту и проверка макетов Учи.ру",
        "category": "Productivity",
        "defaultPrompt": ["Примени uchi-design-guide к задаче Учи.ру и проверь версию скилла."],
    }
    portable = {
        "$schema": "https://agent-plugins.org/schemas/1.0.0/plugin.schema.json",
        **meta,
        "extensions": {"com.openai": {"interface": ui}},
    }
    legacy = {**meta, "skills": "./skills/", "interface": ui}
    return {
        key: (json.dumps(value, indent=2, ensure_ascii=False) + "\n").encode("utf-8")
        for key, value in (("plugin.json", portable), (".codex-plugin/plugin.json", legacy))
    }


def pack(target, files):
    with ZipFile(target, "w") as archive:
        for name, content in sorted(files.items()):
            info = ZipInfo(name, (1980, 1, 1, 0, 0, 0))
            info.create_system = 3
            info.external_attr = 0o100644 << 16
            archive.writestr(info, content, compress_type=ZIP_DEFLATED, compresslevel=9)


def linked_entry(files, version):
    """Копия для чтения без установки. Все внутренние ссылки ведут на один тег."""
    base = ("https://raw.githubusercontent.com/Artemiskandirov/uchi-design-guide/"
            f"v{version}/.agents/skills/{NAME}/")

    def absolute(match):
        path = match[1]
        if path.startswith(("https://", "#")):
            return match[0]
        if path.split("#")[0] not in files:
            raise ValueError(f"Нет файла для ссылки {path}")
        return "](" + base + path + ")"

    source = files["SKILL.md"].decode("utf-8")
    return re.sub(r"\]\(([^)]+)\)", absolute, source).encode("utf-8")


def build(destination):
    files = sources()
    version = files["VERSION"].decode("ascii").strip()
    if not re.fullmatch(r"(?:0|[1-9][0-9]{0,8})(?:\.(?:0|[1-9][0-9]{0,8})){2}", version):
        raise ValueError("Ожидается версия X.Y.Z")
    if f"Версия **{version}**." not in files["SKILL.md"].decode("utf-8"):
        raise ValueError("Версии в SKILL.md и VERSION расходятся")
    destination.mkdir(exist_ok=True, parents=True)
    (destination / "VERSION").write_bytes(files["VERSION"])
    (destination / "SKILL.md").write_bytes(linked_entry(files, version))
    standalone = {f"{NAME}/{key}": data for key, data in files.items()}
    pack(destination / STANDALONE, standalone)
    plugin = {f"skills/{key}": data for key, data in standalone.items()}
    pack(destination / PLUGIN, {**manifests(version), **plugin})
    sums = []
    for name in ("VERSION", "SKILL.md", STANDALONE, PLUGIN):
        digest = sha256((destination / name).read_bytes()).hexdigest()
        sums.append(f"{digest}  {name}\n")
    (destination / "SHA256SUMS").write_text("".join(sums), encoding="ascii")
    return version


if __name__ == "__main__":
    print(f"Релиз {build(ROOT / 'dist')} собран в dist/")
