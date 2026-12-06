import tempfile
import unittest
from pathlib import Path

import trial_ai_calls as tr


class TrialTest(unittest.TestCase):
    def test_make_and_check_with_repeats(self):
        with tempfile.TemporaryDirectory() as d:
            out = Path(d)
            n = tr.make(out, 4, repeat=2)
            self.assertEqual(n, 8)
            self.assertEqual(len(list(out.glob("prompt_*.txt"))), 8)
            self.assertEqual((out / "prompt_000.txt").read_text(), (out / "prompt_004.txt").read_text())
            (out / "answer_000.txt").write_text("推薦します")
            (out / "usage.csv").write_text("k,tokens,ms\n0,40000,10000\n")
            text = tr.check(out)
            self.assertIn("指示文 8 件、答え 1 件、確認を通った答え 0 件", text)
            self.assertIn("JSONとして読めない 1件", text)
            self.assertTrue((out / "summary.md").exists())
