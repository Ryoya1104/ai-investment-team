import io
import json
from contextlib import redirect_stdout
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

import cloud_continuity as audit


class ContinuityTest(TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name) / "synthetic"

    def test_fresh_process_can_read_without_recreating(self):
        with patch("urllib.request.OpenerDirector.open", side_effect=AssertionError), \
                patch("subprocess.run", side_effect=AssertionError):
            created = audit.start(self.root)
        def snapshot():
            return {p: (p.read_bytes(), p.stat().st_mtime_ns)
                    for p in self.root.rglob("*") if p.is_file()}
        before = snapshot()
        with patch("cloud_preview.prepare", side_effect=AssertionError), \
                patch("light_schedule.job", side_effect=AssertionError), \
                patch("subprocess.run", side_effect=AssertionError), redirect_stdout(io.StringIO()) as out:
            self.assertEqual(audit.main(["check", "--root", str(self.root), "--sha", created["sha"]]), 0)
        replay = json.loads(out.getvalue())
        self.assertEqual(replay, dict(created, status="verified"))
        self.assertEqual((replay["companies"], replay["roles"]), (2, 3))
        self.assertEqual(before, snapshot())
        self.assertFalse((self.root / "fixture" / "journal").exists())
        with self.assertRaises(FileExistsError):
            audit.start(self.root)

    def test_missing_directory_and_wrong_receipt_never_initialize(self):
        with self.assertRaises(OSError):
            audit.check(self.root, "0"*64)
        self.assertFalse(self.root.exists())
        first = audit.start(self.root)
        second = audit.start(self.root.parent / "another")
        self.assertNotEqual(first["sha"], second["sha"])
        with self.assertRaises(ValueError):
            audit.check(self.root, second["sha"])

    def test_changes_in_material_answer_or_report_block_replay(self):
        saved = audit.start(self.root)
        for group in ("bars", "inputs", "responses"):
            file = next((self.root / "fixture" / group).rglob("*.json"))
            body = file.read_bytes()
            file.unlink()
            with self.assertRaises(ValueError):
                audit.check(self.root, saved["sha"])
            self.assertFalse(file.exists())
            file.write_bytes(body + b" ")
            with self.assertRaises(ValueError):
                audit.check(self.root, saved["sha"])
            file.write_bytes(body)
        with patch("cloud_preview.review", return_value="changed"), self.assertRaises(ValueError):
            audit.check(self.root, saved["sha"])
        with redirect_stdout(io.StringIO()) as out:
            self.assertEqual(audit.main(["check", "--root", str(self.root), "--sha", "invalid"]), 1)
        self.assertNotIn(str(self.root), out.getvalue())
