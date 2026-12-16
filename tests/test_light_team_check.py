import tempfile
import unittest
from copy import deepcopy
from pathlib import Path
from unittest.mock import patch

import light_dates
import light_news
import light_packet
import light_rehearsal
import light_team_check as check
from swing.forward import digest


class CheckTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        folder = tempfile.TemporaryDirectory()
        cls.addClassCleanup(folder.cleanup)
        cls.root = Path(folder.name)
        records, _ = light_rehearsal.run(cls.root)
        links, packet = records[-1]
        day = cls.day = links["date"]
        cls.run_data = dict(started=links["reviewed"], finished=links["reviewed"], events=[
            dict(kind="prices", date=day, status="history_shortfall"),
            dict(kind="roster", date=day, status="checked", study={}),
            dict(kind="links", date=day, status="checked", reviewed=links["reviewed"],
                 sha256=digest(links), packet=dict(sha256=digest(packet), counts=light_packet.counts(packet),
                                                 targets=2),
                 dates=light_dates.counts(light_dates.attach(cls.root, links)),
                 disclosures=light_news.summary(light_news.build(cls.root, links)))])

    def test_inputs_without_network_or_inference(self):
        with patch("urllib.request.urlopen") as web, patch("local_analyst.infer") as infer:
            result = check.inspect(self.root, self.run_data, self.day)
            self.assertEqual(result["prepared"], dict(trend=2, breakout=2, news=2, fundamental=1, rebound=2))
            self.assertEqual(result["max_calls"], 18)
            self.assertEqual(result["model_calls"], 0)
            result["rows"]["S01"]["name"] = "<script>"
            text = check.render(result)
            self.assertNotIn("<script>", text)
            for item in ("通常の候補作成は停止", "前年同期不足", "予定未確認", "営業利益-25.00%", "最大18回",
                         'href="#S01"', 'id="S01"', "&lt;script&gt;"):
                self.assertIn(item, text)
            web.assert_not_called()
            infer.assert_not_called()

    def test_inconsistent_snapshot_stops(self):
        for key in ("disclosures", "dates", "packet"):
            changed = deepcopy(self.run_data)
            changed["events"][-1][key]["sha256"] = "wrong"
            with self.assertRaises(ValueError):
                check.inspect(self.root, changed, self.day)

    def test_missing_schedule_distinct_from_known(self):
        self.assertEqual(check.calendar_label({"status": "empty"}), "予定未確認")
        self.assertEqual(check.calendar_label({"undecided": [{}]}), "発表日未定")
        self.assertEqual(check.calendar_label({"status": "observed", "upcoming": [{"SchDate": "2024-09-01"}]}),
                         "2024-09-01")
