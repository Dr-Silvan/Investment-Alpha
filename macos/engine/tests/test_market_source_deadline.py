import json
import subprocess
import unittest
from unittest.mock import patch

from market_sources_v2 import fetch_all


class FakeProcess:
    def __init__(self, timeout=False, payload=None):
        self.timeout = timeout
        self.payload = payload or {'error': 'TEST_SOURCE_MISSING'}
        self.returncode = None
        self.killed = False

    def communicate(self, timeout=None):
        if self.timeout and not self.killed:
            raise subprocess.TimeoutExpired('fixture', timeout)
        self.returncode = -9 if self.killed else 0
        return json.dumps(self.payload).encode(), None

    def kill(self):
        self.killed = True
        self.returncode = -9

    def poll(self):
        return self.returncode


class MarketDeadlineTests(unittest.TestCase):
    def test_timeout_kills_children_without_network_or_orphans(self):
        processes = [FakeProcess(timeout=True) for _ in range(4)]
        with patch('market_sources_v2.subprocess.Popen', side_effect=processes) as spawn:
            result = fetch_all('2026-10-21', provider_timeout=.001, total_timeout=.01)
        self.assertEqual(spawn.call_count, 4)
        self.assertTrue(all(p.killed for p in processes))
        self.assertTrue(all(result[k]['error'] == 'FETCH_DEADLINE_EXCEEDED' for k in ('SPX', 'VIX', 'PCR','PriceProxy')))
        self.assertIn('Breadth', result)

    def test_failure_of_one_provider_does_not_erase_others(self):
        processes = [FakeProcess(timeout=True), FakeProcess(), FakeProcess(),FakeProcess()]
        with patch('market_sources_v2.subprocess.Popen', side_effect=processes):
            result = fetch_all('2026-10-21')
        self.assertEqual(result['SPX']['error'], 'FETCH_DEADLINE_EXCEEDED')
        self.assertEqual(result['VIX']['error'], 'TEST_SOURCE_MISSING')
        self.assertFalse(processes[1].killed)


if __name__ == '__main__': unittest.main()
