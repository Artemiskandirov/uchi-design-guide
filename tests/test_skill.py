"""Проверки пакета и сценариев проверки версии без сетевого доступа."""

import csv
from hashlib import sha256
from io import BytesIO, StringIO
import json
from pathlib import Path
import re
import socket
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from urllib.error import URLError
from zipfile import ZipFile

from tools import build_release as build

sys.path.insert(0, str(build.SKILL / "scripts"))
import check_layout as layout
import check_mobile_csv as mobile
import check_update as update


class VersionTests(unittest.TestCase):
    def compare(self, latest, local="1.9.0"):
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / "VERSION"
            path.write_text(local + "\n", encoding="ascii")
            result = update.check(path, lambda: latest)
            self.assertEqual(path.read_text(encoding="ascii"), local + "\n")
            return result

    def test_current(self):
        self.assertEqual(self.compare("1.9.0\n"), {
            "installed": "1.9.0", "status": "current", "latest": "1.9.0",
        })

    def test_upgrade_compares_numbers(self):
        result = self.compare("1.10.0")
        self.assertEqual(result["status"], "update_available")
        self.assertEqual(result["release"], update.BASE + "/tag/v1.10.0")

    def test_no_downgrade(self):
        self.assertEqual(self.compare("1.9.99", "2.0.0")["status"], "ahead")

    def test_invalid_response(self):
        for value in ("", "1.2", "1.02.3", "x.y.z", "1.2.3-beta", "1.2.3\ntext",
                      "https://example.org", "<html>error</html>", "1.2.9999999999"):
            with self.subTest(value=value):
                self.assertEqual(self.compare(value)["status"], "unavailable")

    def test_offline(self):
        for failure in (TimeoutError(), URLError("offline"), ConnectionResetError()):
            def offline():
                raise failure
            self.assertEqual(update.check(read_remote=offline)["status"], "unavailable")

    def test_missing_local_version(self):
        with TemporaryDirectory() as tmp:
            result = update.check(Path(tmp) / "missing", lambda: self.fail("Лишний запрос"))
            self.assertEqual(result["status"], "unavailable")

    def test_public_request(self):
        with patch.object(update, "urlopen") as opener:
            response = BytesIO(b"1.2.3\n")
            response.status = 200
            opener.return_value = response
            self.assertEqual(update.fetch(), "1.2.3")
            req = opener.call_args.args[0]
            self.assertEqual(req.get_method(), "GET")
            self.assertEqual(req.full_url, "https://github.com/Artemiskandirov/"
                             "uchi-design-guide/releases/latest/download/VERSION")
            self.assertIsNone(req.data)
            self.assertFalse(req.has_header("Authorization"))
            self.assertLessEqual(opener.call_args.kwargs["timeout"], 5)

    def test_retry_once_after_timeout(self):
        for failure in (TimeoutError(), URLError(TimeoutError()), socket.timeout(), URLError(socket.timeout())):
            with self.subTest(failure=failure), patch.object(update, "urlopen") as opener:
                response = BytesIO(b"1.2.3\n")
                response.status = 200
                opener.side_effect = [failure, response]
                self.assertEqual(update.fetch(), "1.2.3")
                self.assertEqual(opener.call_count, 2)
                self.assertEqual([a.kwargs["timeout"] for a in opener.call_args_list], [5, 12])
                for args in opener.call_args_list:
                    self.assertEqual(args.args[0].full_url, update.LATEST)

    def test_timeout_limit(self):
        with patch.object(update, "urlopen", side_effect=URLError(TimeoutError())) as opener:
            self.assertEqual(update.check()["status"], "unavailable")
            self.assertEqual(opener.call_count, 2)

    def test_no_retry_on_other_network_errors(self):
        with patch.object(update, "urlopen", side_effect=URLError("offline")) as opener:
            self.assertEqual(update.check()["status"], "unavailable")
            self.assertEqual(opener.call_count, 1)

    def test_oversized_response(self):
        with patch.object(update, "urlopen") as opener:
            response = BytesIO(b"2.0.0" + b" " * 60)
            response.status = 200
            opener.return_value = response
            self.assertEqual(update.check(read_remote=update.fetch)["status"], "unavailable")


class PackageTests(unittest.TestCase):
    def test_entry_and_references(self):
        entry = (build.SKILL / "SKILL.md").read_text(encoding="utf-8")
        self.assertTrue(entry.startswith("---\nname: " + build.NAME + "\n"))
        self.assertIn(update.LATEST, entry)
        self.assertIn("scripts/check_update.py", entry)
        self.assertIn("## " + update.LOCAL.read_text().strip() + " ·",
                      (build.ROOT / "CHANGELOG.md").read_text(encoding="utf-8"))
        refs = list((build.SKILL / "references").glob("*.md"))
        self.assertGreaterEqual(len(refs), 10)
        for file in refs:
            self.assertIn("references/" + file.name, entry)

    def test_static_workflow(self):
        files = [build.SKILL / "SKILL.md", *(build.SKILL / "references").glob("*.md")]
        rules = "\n".join(file.read_text(encoding="utf-8") for file in files)
        self.assertNotRegex(rules.lower(), r"приложи(?:те)? (?:ссылку на )?прототип|"
                            r"проверяемый кликами|работающий прототип|"
                            r"если нужен кликабельный|какой путь кликабелен|"
                            r"покаж(?:и|ите) фрагмент|старт прототипа, проверенные")
        entry = files[0].read_text(encoding="utf-8")
        for rule in ("без запуска Figma Prototype", "целым экраном", "16–24 px", "от 64 px"):
            self.assertIn(rule, entry)

    def test_layout_review(self):
        review = (build.SKILL / "references/states-and-handoff.md").read_text(encoding="utf-8")
        for case in ("132 px", "clipsContent", "Смысл", "Близость", "Читаемость", "Статика"):
            self.assertIn(case, review)
        assembly = (build.SKILL / "references/assembly.md").read_text(encoding="utf-8")
        self.assertIn("## Как связать подпись и экран", assembly)
        self.assertIn("вертикальный Auto Layout", assembly)

    def test_local_links(self):
        for path in (*build.SKILL.rglob("*.md"), *build.ROOT.glob("*.md")):
            for url in re.findall(r"\]\(([^)]+)\)", path.read_text(encoding="utf-8")):
                if url.startswith(("https://", "#")):
                    continue
                target = (path.parent / url.split("#")[0]).resolve()
                self.assertTrue(target.is_file() or target == build.SKILL.resolve(), (path.name, url))

    def test_archives_and_hashes(self):
        with TemporaryDirectory() as tmp:
            dest = Path(tmp)
            version = build.build(dest)
            copies = dict(build.sources())
            for archive, prefix in ((build.STANDALONE, ""), (build.PLUGIN, "skills/")):
                with ZipFile(dest / archive) as zipfile:
                    self.assertIsNone(zipfile.testzip())
                    for path, source in copies.items():
                        self.assertEqual(zipfile.read(prefix + build.NAME + "/" + path), source)
                    if archive == build.PLUGIN:
                        for manifest in ("plugin.json", ".codex-plugin/plugin.json"):
                            self.assertEqual(json.loads(zipfile.read(manifest))["version"], version)
                    self.assertEqual(len(zipfile.namelist()), len(copies) + (2 if prefix else 0))
            sums = (dest / "SHA256SUMS").read_text()
            self.assertEqual(len(sums.splitlines()), 4)
            for line in sums.splitlines():
                digest, path = line.split()
                self.assertEqual(sha256((dest / path).read_bytes()).hexdigest(), digest)
            build.build(dest)
            self.assertEqual(sums, (dest / "SHA256SUMS").read_text())


class LayoutTests(unittest.TestCase):
    def row(self, **kwargs):
        return {"own": 20, "previous": 72, "base": [390, 844],
                "actual": [390, 844], **kwargs}

    def test_whole_window_and_adaptive(self):
        rows = [self.row(previous=None), self.row(), self.row(base=[640, 930], actual=[640, 930])]
        self.assertEqual(layout.inspect_pairs(rows), [])

    def test_wrong_caption_and_cropped_state(self):
        bad = self.row(own=132, previous=24, actual=[390, 418])
        result = layout.inspect_pairs([self.row(), bad])
        self.assertEqual(result[0]["row"], 2)
        self.assertEqual(result[0]["issues"], ["proximity", "window"])

    def test_cropped_panel_and_overlap(self):
        result = layout.inspect_pairs([self.row(actual=[390, 432]), self.row(own=-4)])
        self.assertEqual(result[0]["issues"], ["window"])
        self.assertIn("overlap", result[1]["issues"])

    def test_custom_spacing_is_advisory(self):
        result = layout.inspect_pairs([self.row(own=32, previous=96)])
        self.assertEqual(result[0]["issues"], [])
        self.assertTrue(result[0]["review_spacing"])

    def test_invalid_dimensions(self):
        for rows in ([], [self.row(base=[390, 0])], [self.row(own=True)], [{}]):
            with self.assertRaises(ValueError):
                layout.inspect_pairs(rows)


class AnalyticsTests(unittest.TestCase):
    def test_mobile_csv(self):
        stream = StringIO()
        writer = csv.writer(stream)
        writer.writerow(mobile.HEADER)
        for key, value in zip(mobile.PROPS, ("profile", "screenview", "<<referrer>>", "", "", "")):
            writer.writerow(["1", "Просмотр", "Переход", "Профиль", key, value,
                             "Пример" if value else "", "", "", "", "", "",
                             "https://www.figma.com/design/example/Test?node-id=1-2"])
        self.assertEqual(mobile.check(StringIO(stream.getvalue())), 1)
        with self.assertRaises(ValueError):
            mobile.check(StringIO(stream.getvalue().replace("?node-id=1-2", "")))


if __name__ == "__main__":
    unittest.main()
