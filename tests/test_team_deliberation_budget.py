from copy import deepcopy
from decimal import Decimal as D
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from swing.forward import digest
import team_deliberation_budget as money
import team_deliberation_cash as original
import team_deliberation_effects as effects
import team_deliberation_matrix as matrix
import team_deliberation_score as score
from tests.test_team_deliberation_effects import experiment
from tests.test_team_monthly_attribution import sample


def dataset():
    source, before, after, extra = experiment()
    _, _, chart, market = sample()
    extra["chart"] = digest(chart)
    panels = matrix.analyze(source, before, after)
    prices = score.analyze(source, before, extra)
    changes = effects.analyze(prices, panels)
    return source, chart, extra, market, prices, panels, changes


class BudgetTest(unittest.TestCase):
    def setUp(self):
        self.inputs = dataset()
        self.source, self.chart, self.extra, self.market, self.prices, self.panels, self.changes = self.inputs
        self.spec = dict(date=self.source["date"])
        self.prior = self.baseline()

    def baseline(self):
        start = (self.source, self.spec, self.chart, self.market, self.extra)
        self.first = money.cash.simulate(*start)
        return original.simulate(*start, self.first, self.prices)

    def test_exact_amounts_and_scenarios(self):
        study = money.simulate(*self.inputs, self.prior)
        self.assertEqual(study["baseline"], digest(self.prior))
        self.assertEqual(study["effects"], digest(self.changes))
        group = study["results"]["full"]
        self.assertEqual(len(group["runs"]), 6)
        self.assertEqual(len(group["runs"]["forward_5"]), 6)
        self.assertEqual(len(study["results"]["new_dates"]["dates"]), 6)
        row = group["effects"]["forward_5"]["primary"]
        self.assertEqual(D(row["pairs"]["plain"]["net"]), -7*D("189.9"))
        self.assertEqual(D(row["interaction"]), 13*D("189.9")-7*D("789.6"))
        self.assertEqual(row["pairs"]["guided"], self.prior["results"]["full"]["pairs"]["forward_5"]["primary"])
        self.assertEqual(D(group["effects"]["reverse_0"]["again"]["interaction"]), -2800)
        none = group["leave_out"][group["dates"][1]]
        self.assertEqual(D(none["fixed"]["interaction"]), -6*D("409.8"))
        self.assertEqual(D(none["fixed"]["interaction"]), D(none["rerun"]["interaction"]))

    def test_identity_months_and_frozen_data(self):
        baseline = deepcopy(self.prior)
        baseline["results"]["new_dates"]["leave_out"].popitem()
        with self.assertRaises(ValueError):
            money.simulate(*self.inputs, baseline)
        wrong = deepcopy(self.prior)
        wrong["results"]["full"]["runs"]["reverse_5"]["dialogue"]["net"] = "0"
        with self.assertRaises(ValueError):
            money.simulate(*self.inputs, wrong)
        self.panels["date"] = "other"
        with self.assertRaises(ValueError):
            money.simulate(*self.inputs, self.prior)
        self.panels["date"] = self.source["date"]
        self.changes["horizons"]["5"]["primary"]["results"]["full"]["with_cash"]["dates"].pop()
        with self.assertRaises(ValueError):
            money.simulate(*self.inputs, self.prior)

    def test_entry_and_replay(self):
        with TemporaryDirectory() as tmp:
            folder = Path(tmp)
            day = self.source["date"]
            ref = SimpleNamespace(folder=folder, anchor=day)
            self.spec = money.cash.plan(folder, self.source, save=True)
            self.prior = self.baseline()
            money.fixed(folder/"scores", day, self.chart, True)
            money.fixed(folder/"cash-with-filings", day, self.first, True)
            money.fixed(folder/"publications"/"reconsider"/day/"cash", day, self.prior, True)
            cmd = ["--from-month", "2024-04-01", "--as-of", day, "--archive", tmp,
                   "--folder", tmp, "--snapshot", day]
            verified = self.changes, self.panels, self.prices, self.extra, self.market
            with patch.object(score.filing, "load", return_value=(ref, (self.source,))), \
                    patch.object(effects, "evaluate", return_value=verified):
                self.assertEqual(money.main([*cmd, "--save"]), 0)
                result, *_ = money.evaluate(ref, (self.source,))
                self.assertFalse(result["orders"])
                self.assertEqual(result["baseline"], digest(self.prior))
