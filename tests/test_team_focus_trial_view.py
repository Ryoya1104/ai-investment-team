from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from swing.forward import digest
import team_focus_trial as focus
import team_focus_trial_view as view
from tests.test_team_focus_trial import packets, runner, sample


def data():
    items = packets()
    for d, (spec, group) in items.items():
        test, rounds, logs = sample()
        test["topics"]["S01"]["根拠資料"].update(B1="高値に届かない", T5="出来高が少ない")
        for rows in test["rows"].values():
            rows["S01"]["次の確認"]["values"][-1] = "T1"
        jobs = focus.original(test["topics"], rounds)
        for log in logs:
            log["request"] = digest(jobs[log["name"]])
        group.update(focus.prepare(test, rounds, logs))
        spec.update(mode="chart", subjects=digest(group))
    source = dict(date=max(items), overlap=[min(items)],
                  packets={d: dict(rows=dict(S01=dict(name="会社<x>"), S02=dict(name="対象外&会社")))
                           for d in items})
    return items, source


class ViewTest(unittest.TestCase):
    def test_main_replays_no_fresh_calls(self):
        items, source = data()
        with TemporaryDirectory() as temp:
            root = Path(temp)
            path = root / "report.html"
            args = ["--folder", temp, "--input", "input.json", "--out", str(path)]
            result, n = focus.conduct(root, items, {}, 16, runner)
            self.assertEqual(n, 16)
            with patch.object(focus, "inputs", return_value=(root, items, {}, source)), \
                    patch.object(focus.chatgpt_research, "infer", side_effect=AssertionError):
                self.assertEqual(view.main(args), 0)
                html = path.read_text(encoding="utf-8")
                self.assertIn("全対象　延べ2社", html)
                self.assertIn("既出日を除外　延べ1社", html)
                self.assertIn("会社&lt;x&gt;", html)
                self.assertIn("対象外&amp;会社", html)
                self.assertNotIn("会社<x>", html)
                self.assertIn("25日線以下", html)
                self.assertIn("出来高が少ない", html)
                self.assertEqual(html.count("4回答一致</span>"), 2)
                self.assertEqual(html.count("<article "), 2)
                self.assertEqual(view.repeat_changes(list(result.values()), "次の確認"),
                                 {"repeat": 4, "separate": 4})
                with self.assertRaises(SystemExit), patch("sys.stderr"):
                    view.main(args)
                saved = root / min(items) / "focus" / "result" / (min(items)+".json")
                saved.write_text("{}", encoding="utf-8")
                args[-1] = str(root / "bad.html")
                with self.assertRaises(ValueError):
                    view.main(args)
                self.assertFalse(Path(args[-1]).exists())

    def test_held_or_nonmatching_labels(self):
        items, source = data()
        with TemporaryDirectory() as temp:
            root = Path(temp)
            focus.conduct(root, items, {}, 2, runner)
            with self.assertRaises(ValueError):
                view.verified(root, items, {}, source)
            focus.conduct(root, items, {}, 16, runner)
            results = view.verified(root, items, {}, source)
            del source["packets"][max(items)]["rows"]["S01"]
            with self.assertRaises(ValueError):
                view.render(source, items, results)

    def test_hold_and_equal_order_with_different_models(self):
        items, source = data()
        day = min(items)
        details = items[day][1]
        with TemporaryDirectory() as temp:
            results, _ = focus.conduct(Path(temp), items, {}, 16, runner)
            r = results[day]
            turns = r["turns"]["separate"]
            for order in focus.ORDERS:
                turns["peer"][order]["S01"]["次の確認"] = "T1"
            r["rows"] = focus.analyze(details["topics"], r["turns"])
            topic = details["topics"]["S01"]
            text = view.verdict(r, "S01", topic)
            self.assertIn("モデルで相違", text)
            self.assertNotIn("順で変化", text)
            self.assertNotIn("4回答一致", text)
            for actor in turns.values():
                for seq in actor.values():
                    seq["S01"]["次の確認"] = "留保"
            r["rows"] = focus.analyze(details["topics"], r["turns"])
            text = view.verdict(r, "S01", topic)
            self.assertIn("全員留保", text)
            self.assertNotIn("4回答一致", text)

    def test_hold_becomes_choice_after_instruction_only(self):
        items, _ = data()
        with TemporaryDirectory() as temp:
            results, _ = focus.conduct(Path(temp), items, {}, 16, runner)
            first = results[min(items)]
            for mode in ("original", "repeat"):
                for actor in first["turns"][mode].values():
                    for seq in actor.values():
                        seq["S01"]["重視する懸念"] = "留保"
            first["turns"]["separate"]["peer"]["debate"]["S01"]["重視する懸念"] = "留保"
            count = view.abstentions([first], "重視する懸念")
            self.assertEqual(count, dict(original=4, repeat=4, separate=1, specific=3, new_hold=0))
            first["turns"]["repeat"]["peer"]["debate_reversed"]["S01"]["重視する懸念"] = "B1"
            self.assertEqual(view.abstentions([first], "重視する懸念")["specific"], 2)

    def test_nothing_to_compare(self):
        groups, source = data()
        for day, (spec, _) in groups.items():
            spec.update(subjects=digest({}), initial="held")
            groups[day] = spec, {}
        with TemporaryDirectory() as temp:
            result = view.verified(Path(temp), groups, {}, source)
            html = view.render(source, groups, result)
            self.assertIn("元の段階で保留 2日", html)
            self.assertNotIn("<article ", html)
