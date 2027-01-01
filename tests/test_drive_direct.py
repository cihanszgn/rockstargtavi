import unittest,types,json,base64,subprocess
from unittest.mock import patch
from drive_direct import DirectBroker,DriveHold,canonical
class DirectTests(unittest.TestCase):
    def test_bounded_signed_transport_only(self):
        b=DirectBroker(['mock'],synthetic=True)
        with patch('drive_direct.subprocess.run',return_value=types.SimpleNamespace(returncode=0,stdout=b'{"synthetic":true}')) as call:
            self.assertEqual(b.rpc('upload',{'chunk':{'size':3}},b'abc'),{'synthetic':True})
            p=json.loads(call.call_args.kwargs['input'])
            self.assertEqual(p['data'],base64.b64encode(b'abc').decode())
            self.assertTrue(p['synthetic'])
            self.assertEqual(call.call_count,1)
    def test_failure_no_fallback(self):
        b=DirectBroker(['mock'],synthetic=True)
        with patch('drive_direct.subprocess.run',return_value=types.SimpleNamespace(returncode=1,stdout=b'',stderr=b'sensitive fake')) as call:
            with self.assertRaisesRegex(DriveHold,'verifier hold'):b.receipt({'chunk':{}})
            self.assertEqual(call.call_count,1)
    def test_malformed_output(self):
        b=DirectBroker(['mock'],synthetic=True)
        with patch('drive_direct.subprocess.run',return_value=types.SimpleNamespace(returncode=0,stdout=b'not-json')):
            with self.assertRaises(DriveHold):b.fresh({})
if __name__=='__main__':unittest.main()

