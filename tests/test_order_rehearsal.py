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
