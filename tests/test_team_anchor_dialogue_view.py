from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
import json
import re
import unittest

from swing.forward import digest
import team_anchor_dialogue_view as view
from tests.test_team_anchor_dialogue import records


def answer(model, job):
    rows = {k: {v: x["enum"][0] for v, x in field["properties"].items()}
            for k, field in job["schema"]["properties"].items()}
    return dict(text=json.dumps(rows), ms=1, input_tokens=2, output_tokens=1, cached_input_tokens=0,
                reported_model=model)


class ViewTest(unittest.TestCase):
    def test_all_turns_from_verified_protocol(self):
        values = records()
        day = next(iter(values))
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            folder = root / "history"
            folder.mkdir()
            name = "社名<script>"
            data = dict(packets={day: dict(rows={"S01": dict(name=name)})})
            (folder / (day+".json")).write_text(json.dumps(data), encoding="utf-8")
            args = root, values, {}
            result, n = view.trial.conduct(*args, 30, answer)
            self.assertEqual(n, 30)
            out = root / "private.html"
            with patch.object(view.trial.anchor, "load", return_value=args):
                status = view.main(["--as-of", day, "--folder", tmp, "--horizon", "3", "--out", str(out)])
            self.assertEqual(status, 0)
            html = out.read_text(encoding="utf-8")
            self.assertIn("社名&lt;script&gt;", html)
            self.assertIn("途中の経過も提示", html)
            self.assertIn("資料外の断定", html)
            self.assertEqual(html.count("強気　独立と同文<small>"), 6)
            self.assertNotIn("<script", html)
            ids = re.findall(r' id="([^"]+)"', html)
            self.assertEqual(len(ids), len(set(ids)))
            self.assertLessEqual(set(re.findall(r'href="#([^"]+)"', html)), set(ids))
            result["groups"]["both"]["summary"]["answer"]["total"] = 99
            result["checksum"] = digest({k: v for k, v in result.items() if k != "checksum"})
            with self.assertRaises(ValueError):
                view.validate(values, result)

    def test_no_answers_is_not_a_success(self):
        values = records()
        day = next(iter(values))
        with self.assertRaises(ValueError):
            view.validate(values, {"state": "held"})
        data = values[day]
        data["rows"]["S01"] = dict(status="missing", daily={})
        data["checksum"] = digest({k: v for k, v in data.items() if k != "checksum"})
        empty = view.trial.study({}, None)
        page = view.render(values, empty, {day: {"S01": "会社"}})
        self.assertIn("条件を満たす高値更新の会社がありません", page)
        self.assertIn("日足の不足で比較しなかった会社　会社", page)
        self.assertNotIn("0/0", page)
