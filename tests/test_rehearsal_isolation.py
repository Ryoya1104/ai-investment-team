"""60営業日試験の計算コードと予行演習の指示を分ける。"""
import unittest

import rehearse_day
import trial_judgment
from swing import forward, lead
from swing.synthetic import make_market


class IsolationTest(unittest.TestCase):
    def test_protocol_source_before_rehearsal_change(self):
        # #338 時点の swing 全体。登録先の計画の照合は引き続き trial_audit で行う。
        market = make_market(3, 150, seed=3)
        source = forward.protocol(market, market["13060"][-1].date)["source"]
        self.assertEqual(forward.digest(source),
                         "3711d8ca52c563995f6eec0bac0116ae9fce8a9e5e1d0f934e783a3c3fdef51f")

    def test_conditional_instruction_only_in_rehearsal_and_examples(self):
        date = "2026-03-10"
        note = "資料の値ですでに満たしていない条件"
        for _, holdings, sheets, _, _ in trial_judgment.LEAD_CASES:
            original = lead.build_lead_prompt(date, sheets, holdings)
            self.assertNotIn(note, original)
            for module in (rehearse_day, trial_judgment):
                text = module.build_lead_prompt(date, sheets, holdings)
                self.assertEqual(text.count(note), 1)
                self.assertIn(note, next(line for line in text.splitlines() if line.startswith("6. ")))
                self.assertEqual(text.split("\n7. ", 1)[1], original.split("\n7. ", 1)[1])
