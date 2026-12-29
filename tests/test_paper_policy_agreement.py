from datetime import timedelta
import hashlib
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch

from paper_book import moment
import paper_policy_agreement as agreement


class AgreementTest(TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.out = Path(tmp.name)
        self.at = moment("2026-03-06", 21)
        self.first = "2026-03-09"
        self.deadline = moment(self.first, 9)
        data = dict(date=self.first, last="2026-04-03", sealed_at=self.at.isoformat(), choice=dict(policy="switch"))
        source = agreement.save_once(self.out/"holdout-plan", self.first, data, indent=2)
        self.args = SimpleNamespace(study=[(), (self.out, "sha", "receipt")],
                                    seal=hashlib.sha256(source.read_bytes()).hexdigest())
        self.state = dict(status="waiting", first=self.first, recorded=0)
        check = patch("paper_policy_holdout.run", return_value=self.state)
        check.start()
        self.addCleanup(check.stop)
        self.path = self.out/"agreement-plan"/(self.first+".json")

    def verify(self, fingerprints):
        agreement.verify([None, SimpleNamespace(out=self.out)], [None, dict(days=[self.first])],
                         [self.args.seal], fingerprints, self.deadline)

    def test_only_after_choice_and_before_first_open(self):
        for a, b in ((self.at, self.deadline), (self.at, self.at-timedelta(seconds=1)),
                     (self.at-timedelta(minutes=1), self.at-timedelta(seconds=1))):
            with self.assertRaises(ValueError):
                agreement.lock(self.args, iter([a, b]).__next__)
        self.state["recorded"] = 1
        with self.assertRaises(ValueError):
            agreement.lock(self.args, lambda: self.at)
        self.assertFalse(self.path.exists())

    def test_registration_is_single_use_bound_to_choice_code_and_fingerprint(self):
        saved = agreement.lock(self.args, lambda: self.at)
        original = self.path.read_bytes()
        fp = saved["agreement_seal"]
        self.verify([fp])
        for seals in ([], [fp, fp], ["0"*64]):
            with self.assertRaises(ValueError):
                self.verify(seals)
        with self.assertRaises(ValueError):
            agreement.lock(self.args, lambda: self.at)
        with patch.object(Path, "read_text", return_value="different"), self.assertRaises(ValueError):
            self.verify([fp])
        self.args.seal = "0"*64
        with self.assertRaises(ValueError):
            self.verify([fp])
        self.assertEqual(original, self.path.read_bytes())
