import unittest
from unittest.mock import patch, MagicMock
import json
from fetch_history import fetch

class FetchTests(unittest.TestCase):
    def test_transient_retry_bounded(self):
        with patch('fetch_history.urllib.request.urlopen',side_effect=ConnectionResetError()) as request,patch('fetch_history.time.sleep'):
            with self.assertRaises(ConnectionResetError):fetch('IBM')
            self.assertEqual(request.call_count,3)
    def test_inconsistent_bar_rejected_with_date(self):
        raw={'chart':{'result':[{'timestamp':[1577975400], 'indicators':{'quote':[{'open':[177.4],'high':[180.6],'low':[177.82],'close':[179.99],'volume':[100]}]}}]}}
        response=MagicMock();response.__enter__.return_value.read.return_value=json.dumps(raw)
        with patch('fetch_history.urllib.request.urlopen',return_value=response):
            with self.assertRaisesRegex(ValueError,'BR .*inconsistent OHLC'):fetch('BR')
