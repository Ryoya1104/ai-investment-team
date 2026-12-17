from datetime import datetime
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from swing.forward import digest
import team_deliberation_live_view as page
from tests.test_team_deliberation import sample
from tests.test_team_deliberation_prices import study, reports


def fixture(revised=True, price=5., topics=True):
    reg, info, extra, result, snapshot = study(revised, topics)
    base = reg["initial"]
    base["rows"]["S01"]["code"] = "12340"
    base["stopped"] = True
    snapshot["report"]["rows"] = {"S01": dict(name="テスト<社名>")}
    info["source"] = digest(snapshot)
    initial = reg, info, extra, result, snapshot
    if revised:
        info["finished"] = reg["deadline"]
    args = SimpleNamespace(supplement=revised)
    with patch.object(page.follow.guard, "verify", return_value=initial), \
            patch.object(page.follow.prices, "evaluate", return_value=(reg, reports(reg, price))):
        bundle = page.follow.evaluate(None, None, args, lambda: datetime.fromisoformat(reg["deadline"]))
    return bundle, sample()[2]["cases"]


class LiveTests(unittest.TestCase):
    def test_table_and_priorities(self):
        html = page.render(*fixture())
        self.assertIn("事前登録の成績に含めない補足", html)
        self.assertIn("締め切り後に完了", html)
        self.assertIn("テスト&lt;社名&gt;", html)
        self.assertNotIn("<社名>", html)
        self.assertIn("1234", html)
        self.assertIn("選択肢を逆順", html)
        self.assertIn("+5.00%", html)
        self.assertIn("-5.000pt", html)
        self.assertIn("日足の未受信", html)
        self.assertIn("期間未到来", html)
        self.assertNotIn("寄り付き前に別枠で登録済み", html)
        self.assertNotIn("<script", html)
        self.assertEqual(html.count('id="S01"'), 1)
        self.assertIn('href="#S01"', html)

    def test_registered_missing_and_none(self):
        html = page.render(*fixture(False, None))
        self.assertIn("寄り付き前に別枠で登録済み", html)
        self.assertIn("一部の価格不足", html)
        self.assertNotIn("-5.000pt", html)
        html = page.render(*fixture(False, topics=False))
        self.assertIn("追加の討論なし", html)
        self.assertNotIn("選択肢を逆順", html)
        bundle, cases = fixture()
        bundle[2]["source"] = "changed"
        with self.assertRaises(ValueError):
            page.render(bundle, cases)

    def test_entry_no_overwrite_and_bad_inputs(self):
        bundle, cases = fixture()
        info = dict(source_sha256=bundle[2]["source"])
        with TemporaryDirectory() as tmp:
            private = Path(tmp)
            target = private/"case.html"
            args = ["--folder", tmp, "--input", "before", "--revised", "after",
                    "--out", str(target), "--supplement"]
            with patch.object(page, "private_folder"), patch.object(page.follow.guard, "root_dir"), \
                    patch.object(page.follow.forward, "ledger_path"), \
                    patch.object(page.team_session, "source", return_value=(info, cases)), \
                    patch.object(page.follow, "evaluate", return_value=bundle):
                with self.assertRaises(SystemExit):
                    page.main(args[:-1])
                self.assertFalse(target.exists())
                self.assertEqual(page.main(args), 0)
                self.assertIn("補足", target.read_text(encoding="utf-8"))
                with self.assertRaises(SystemExit):
                    page.main(args)
