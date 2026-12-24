import unittest
from unittest.mock import patch

import order_rehearsal


class OrderRehearsalTests(unittest.TestCase):
    def test_simulated_faults_without_external_services(self):
        with patch("socket.socket.connect", side_effect=AssertionError) as network, \
             patch("subprocess.Popen", side_effect=AssertionError) as launch:
            results = order_rehearsal.run()
            self.assertEqual(len(results), 9)
            self.assertEqual(results["duplicate"]["reserved"], 1)
            self.assertEqual(results["offline"]["reserved"], 0)
            self.assertTrue(all(x["stopped"] for x in results.values()))
            self.assertEqual({k for k, v in results.items() if v["unprotected"]},
                             {"sell_rejected", "sell_timeout", "expired", "after_fill"})
            network.assert_not_called()
            launch.assert_not_called()

    def test_weekend_and_expiry_keep_distinct_states(self):
        with patch("socket.socket.connect", side_effect=AssertionError), \
             patch("subprocess.Popen", side_effect=AssertionError):
            unfilled = order_rehearsal.overnight(False)
            held = order_rehearsal.overnight(True)
        self.assertEqual([s["status"] for s in unfilled], ["pending", "pending", "closed"])
        self.assertTrue(all(s["realized"] == 0 for s in unfilled))
        self.assertEqual([s["status"] for s in held],
                         ["pending", "pending", "held", "covered", "held", "held", "covered", "closed"])
        self.assertEqual([s["count"] for s in held], [1, 1, 2, 3, 3, 3, 4, 5])
        self.assertEqual([s["day"] for s in held if s["unprotected"]],
                         ["2026-01-19", "2026-01-20", "2026-01-21"])
        self.assertEqual(held[-1]["realized"], -110)
        self.assertFalse(any(s["realized"] for s in held[:-1]))

    def test_overnight_detects_a_retry_after_confirmation(self):
        original = order_rehearsal.reserve

        def retry(path, day, connected):
            if order_rehearsal.book.read(path, day)["status"] == "closed":
                return True
            return original(path, day, connected)

        with patch.object(order_rehearsal, "reserve", side_effect=retry):
            with self.assertRaisesRegex(ValueError, "重複"):
                order_rehearsal.overnight(False)
