import io
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

import cloud_preview as cloud


class CloudTest(TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.api = cloud.Fixture()
        self.now = self.api.now

    def prepare(self):
        return cloud.prepare(self.root, lambda: self.api, lambda: self.now, min_stocks=30)

    def test_demo_never_connects(self):
        with patch("urllib.request.OpenerDirector.open", side_effect=AssertionError), \
                patch("subprocess.run", side_effect=AssertionError), \
                patch("sys.stdout", new_callable=io.StringIO) as out:
            self.assertEqual(cloud.main(["--demo"]), 0)
        self.assertIn("2社", out.getvalue())
        self.assertIn("定型応答", out.getvalue())

    def test_sample_cli_isolated_from_real_input(self):
        with patch.object(Path, "home", return_value=self.root), \
                patch("cloud_preview.client_for", side_effect=AssertionError), \
                patch("sys.stdout", new_callable=io.StringIO) as out:
            self.assertEqual(cloud.main(["--sample", "--review"]), 0)
            first = cloud.parse(out.getvalue())
            self.assertTrue(first["sample"])
            self.assertEqual(first["role"], "analysis")
            out.seek(0)
            out.truncate()
            raw = '{"id":"' + first["id"] + '","answers":{"S01":"保留","S02":"保留"}}'
            with patch("sys.stdin", io.StringIO(raw)):
                self.assertEqual(cloud.main(["--sample", "--answer"]), 0)
            self.assertEqual(cloud.parse(out.getvalue())["role"], "challenge")
            self.assertFalse((self.root / ".autovest-cloud-preview").exists())

    def test_no_key_and_no_secret_in_errors(self):
        with patch.object(Path, "home", return_value=self.root), \
                patch.dict(os.environ, {"JQUANTS_API_KEY": ""}), \
                patch("cloud_preview.client_for", side_effect=RuntimeError("never-log")) as factory, \
                patch("light_schedule.now", return_value=self.now), \
                patch("sys.stdout", new_callable=io.StringIO) as out:
            self.assertEqual(cloud.main(["--collect"]), 1)
            factory.assert_not_called()
            os.environ["JQUANTS_API_KEY"] = "never-log"
            self.assertEqual(cloud.main(["--collect"]), 1)
            factory.assert_called_once()
            self.assertEqual(cloud.main(["--review"]), 1)
            self.assertNotIn("never-log", out.getvalue())
            for file in self.root.rglob("*.json"):
                self.assertNotIn("never-log", file.read_text(encoding="utf8"))

    def test_before_window_and_closed_market(self):
        self.now = self.now.replace(hour=20, minute=14)
        with self.assertRaises(ValueError):
            self.prepare()
        self.assertFalse(list(self.root.iterdir()))
        self.now = self.api.now + cloud.timedelta(days=3)
        self.assertIsNone(self.prepare())
        self.assertFalse((self.root / "bars").exists())

    def test_replay_rejects_stale_wrong_or_incomplete_inputs(self):
        path = self.prepare()
        with patch.object(self.api, "_get", side_effect=AssertionError):
            self.assertEqual(path, self.prepare())
        begin = cloud.review(path, self.now)
        self.assertNotIn("10910", begin["prompt"])
        self.assertIn("前年同期比で営業増益", begin["prompt"])
        self.assertIn("前年同期の資料不足", begin["prompt"])
        with self.assertRaises(ValueError):
            cloud.review(path, self.now + cloud.timedelta(days=1))
        with self.assertRaises(cloud.team_session.Pending):
            cloud.review(path, self.now, dict(id=begin["id"], answers={"S01": "候補 T1"}))
        self.assertEqual(cloud.review(path, self.now), begin)
        reply = dict(id=begin["id"], answers=dict(S01="候補 F2", S02="保留"))
        challenge = cloud.review(path, self.now, reply)
        self.assertEqual(challenge["role"], "challenge")
        with self.assertRaises(cloud.team_session.Pending):
            cloud.review(path, self.now, reply)
        lead = cloud.review(path, self.now, dict(id=challenge["id"], answers=dict(S01="重大 T5", S02="該当なし")))
        with self.assertRaises(cloud.team_session.Pending):
            cloud.review(path, self.now, dict(id=lead["id"], answers=reply["answers"]))
        self.assertEqual(cloud.review(path, self.now), lead)
        result = cloud.review(path, self.now, dict(id=lead["id"], answers=dict(S01="見送り T5", S02="保留")))
        self.assertIn("統括　見送り", result)
        self.assertEqual(result, cloud.review(path, self.now))
        with self.assertRaises(ValueError):
            cloud.review(path, self.now, reply)
        file = self.root / "responses" / "analysis" / path.name
        file.write_text(file.read_text(encoding="utf8").replace("候補 F2", "候補 F1"), encoding="utf8")
        with self.assertRaises(cloud.team_session.Pending):
            cloud.review(path, self.now)
        self.assertFalse((self.root / "journal").exists())
