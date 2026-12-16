import io
import os
import subprocess
import sys
import tempfile
import unittest
from datetime import date, timedelta
from pathlib import Path
from unittest.mock import Mock, patch

import light_setup as setup


class SetupTest(unittest.TestCase):
    def test_default_is_offline_and_cleans_up(self):
        with tempfile.TemporaryDirectory() as tmp, patch.dict(os.environ, LOCALAPPDATA=tmp), \
                patch("light_setup.JQuantsClient") as api, patch("getpass.getpass") as prompt, \
                patch("urllib.request.urlopen") as network, patch("builtins.print"):
            base = Path(tmp) / "Autovest"
            sentinel = base / "jquants-light" / "untouched"
            sentinel.parent.mkdir(parents=True)
            sentinel.write_bytes(b"original")
            self.assertEqual(setup.main([]), 0)
            self.assertEqual(list(base.iterdir()), [sentinel.parent])
            self.assertEqual(sentinel.read_bytes(), b"original")
            api.assert_not_called()
            prompt.assert_not_called()
            network.assert_not_called()

    def test_check_previous_business_day_only(self):
        api = Mock()
        monday = date(2026, 12, 14)
        days = [monday - timedelta(days=i) for i in range(1, 22)]
        calendar = [dict(Date=d.isoformat(), HolDiv=int(d.weekday() < 5)) for d in days]
        quote = dict(Date="2026-12-11", Code="13060", O=10, H=10, L=10, C=10, Vo=5, Va=50, AdjFactor=1)
        api._get.side_effect = [calendar, [quote]]
        self.assertEqual(setup.check_access(api, monday), quote["Date"])
        api._get.assert_called_with("/equities/bars/daily", {"date": quote["Date"], "code": "13060"})
        for bad in ([], [dict(quote, Date="2026-12-10")], [dict(quote, Vo=0)]):
            api._get.side_effect = [calendar, bad]
            with self.assertRaises(ValueError):
                setup.check_access(api, monday)
        api._get.side_effect = [calendar[1:]]
        with self.assertRaises(ValueError):
            setup.check_access(api, monday)

    def test_redirected_input_never_waits_for_key(self):
        for source in (subprocess.PIPE, subprocess.DEVNULL):
            proc = subprocess.run([sys.executable, setup.__file__, "--check-access"], stdin=source,
                                  capture_output=True, timeout=8)
            self.assertEqual(proc.returncode, 2)
            self.assertFalse(proc.stderr)

    def test_no_input_no_network_and_errors_never_print_key(self):
        with patch("light_setup.JQuantsClient") as api, patch("getpass.getpass") as prompt, \
                patch("light_setup.interactive_input", return_value=True), patch("sys.stdout", new_callable=io.StringIO) as out:
            prompt.return_value = ""
            self.assertEqual(setup.main(["--check-access"]), 1)
            api.assert_not_called()
            prompt.return_value = "fixture-value"
            api.return_value._get.side_effect = ValueError(prompt.return_value)
            self.assertEqual(setup.main(["--check-access"]), 2)
            self.assertNotIn(prompt.return_value, out.getvalue())
