import os,sys,tempfile,unittest,threading,json,urllib.request,http.cookiejar
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
class HostTests(unittest.TestCase):
    def test_private_cookie_and_origin_guard(self):
        with tempfile.TemporaryDirectory() as tmp:
            os.environ['PULSE_LEDGER_HOME']=tmp
            os.environ['PULSE_ENGINE_PATH']=str(Path(__file__).resolve().parents[2]/'signal_engine')
            import mac_host as host
            host.server.init_db()
            httpd=host.ThreadingHTTPServer(('127.0.0.1',0),host.Handler)
            thread=threading.Thread(target=httpd.serve_forever,daemon=True);thread.start()
            base=f'http://127.0.0.1:{httpd.server_port}'
            try:
                with self.assertRaises(urllib.error.HTTPError) as e:urllib.request.urlopen(base+'/api/dashboard')
                self.assertEqual(e.exception.code,403)
                opener=urllib.request.build_opener(urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))
                self.assertEqual(opener.open(base+'/__open?token='+host.TOKEN).status,200)
                result=json.load(opener.open(base+'/api/dashboard'));self.assertIsInstance(result,dict)
                req=urllib.request.Request(base+'/api/settings',data=b'{"accountValue":777}',headers={'Content-Type':'application/json','Origin':'https://untrusted.example'})
                with self.assertRaises(urllib.error.HTTPError):opener.open(req)
                req=urllib.request.Request(base+'/api/settings',data=b'{"accountValue":777}',headers={'Content-Type':'application/json','Origin':base})
                self.assertEqual(opener.open(req).status,200)
                self.assertTrue(host.DIRTY.is_set())
                self.assertIn('status',json.load(opener.open(base+'/api/cloud-status')))
            finally:httpd.shutdown();thread.join();httpd.server_close()

class KeychainAdapterTests(unittest.TestCase):
    def test_mac_credentials_use_keychain_not_files(self):
        from unittest.mock import patch
        import secure_store
        with tempfile.TemporaryDirectory() as tmp, patch('keyring.backends.macOS.Keyring') as cls:
            path=Path(tmp)/'credentials.bin'
            secure_store.mac_save(path,'test-key','test-secret')
            cls.return_value.set_password.assert_called_once()
            self.assertFalse(path.exists())
            cls.return_value.get_password.return_value='{"apiKey":"test-key","apiSecret":"test-secret"}'
            self.assertEqual(secure_store.mac_load(path)['apiKey'],'test-key')
