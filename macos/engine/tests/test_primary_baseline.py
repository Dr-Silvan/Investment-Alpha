"""Frozen regression contract; this does not certify indicator numerical parity."""
import hashlib
import json
from pathlib import Path
import shutil
import socket
import tempfile
import unittest
from unittest.mock import patch

from scan_watchlist import scan_one
from notify_signals import messages

FIXTURE = Path(__file__).parent / 'fixtures/primary_baseline_v1'


class PrimaryBaselineTests(unittest.TestCase):
    def test_frozen_inputs_and_primary_contract(self):
        manifest = json.loads((FIXTURE / 'manifest.json').read_text())
        for name, digest in manifest['sha256'].items():
            self.assertEqual(hashlib.sha256((FIXTURE / name).read_bytes()).hexdigest(), digest, name)
        expected = json.loads((FIXTURE / 'expected.json').read_text())
        with tempfile.TemporaryDirectory() as folder, patch.object(
            socket.socket, 'connect', side_effect=AssertionError('Offline regression only')
        ):
            out = Path(folder)
            shutil.copytree(FIXTURE / 'history', out / 'history')
            rows = [
                {k: v for k, v in scan_one(symbol, out, False).items() if k not in ('supplemental','laser','harmonic_signal')}
                for symbol in manifest['symbols']
            ]
            # harmonic_signal is an additive layer added after this fixture was frozen,
            # excluded like supplemental/laser so the frozen AVWAP contract still applies.
            # User-authorized v5 tightens Discount only. Preserve the frozen
            # AVWAP inputs/results and zone geometry; do not rewrite S0 fixtures.
            self.assertEqual([{k:v for k,v in r.items() if k!='discount'} for r in rows],
                             [{k:v for k,v in r.items() if k!='discount'} for r in expected['rows']])
            for current,old in zip(rows,expected['rows']):
                for a,b in zip(current['discount']['layers'],old['discount']['layers']):
                    for key in ('top','bottom','atr','proximity_top','premium_bottom'):
                        self.assertEqual(a.get(key),b.get(key))
                for event in current['discount']['events']:
                    if event['kind']=='BUY_CANDIDATE':
                        self.assertLessEqual(event['rsi'],30)
                        self.assertTrue(any(e['kind']=='BUY_CANDIDATE' and e['period']==event['period'] for e in old['discount']['events']))
            keys = [key for key, _ in messages(
                {'results': expected['rows']}, expected['session'], discount_enabled=True
            )]
            self.assertEqual(keys, expected['event_keys'])


if __name__ == '__main__':
    unittest.main()
