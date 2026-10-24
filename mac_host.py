"""PulseDesk's private loopback host. No scheduler, browser launch, or orders."""
import os,sys,json,secrets,hmac,time,threading,sqlite3,contextlib
from pathlib import Path
from urllib.parse import urlparse,parse_qs
from http.cookies import SimpleCookie
from http.server import ThreadingHTTPServer

BASE=Path(os.environ.get('PULSE_LEDGER_HOME',str(Path.home()/'Library/Application Support/PulseDesk')))
sys.path.insert(0,os.environ.get('PULSE_ENGINE_PATH',str(BASE/'engine')))
from cloud_archive import archive,restore_if_missing,CLOUD
import server
from secure_store import mac_save,mac_load,mac_delete

server.DATA=BASE/'investment-data';server.DATA.mkdir(parents=True,exist_ok=True)
server.DB_PATH=server.DATA/'workstation.db'
server.PROVIDER_CREDENTIALS=server.DATA/'market-provider.bin'
server.PROVIDER_PREFERENCES=server.DATA/'market-provider.json'
server.save_credentials=mac_save;server.load_credentials=mac_load;server.delete_credentials=mac_delete
original_provider_status=server.provider_status
def provider_status():
    result=original_provider_status();result['credentialStorage']='macOS Keychain';return result
server.provider_status=provider_status
TOKEN=secrets.token_urlsafe(32);STATUS={'status':'preparing'}
DIRTY=threading.Event();STOP=threading.Event()
original_connect=server.connect
@contextlib.contextmanager
def connect():
    changed=False
    with original_connect() as db:
        yield db
        changed=db.total_changes>0
    if changed:DIRTY.set()
server.connect=connect

class Handler(server.Handler):
    def log_message(self,*args):pass  # never log bootstrap token or private record URLs
    def request_is_allowed(self,*,mutating=False):
        if not super().request_is_allowed(mutating=mutating):return False
        try:
            cookies=SimpleCookie(self.headers.get('Cookie',''));value=cookies['pulse_session'].value
            return hmac.compare_digest(value,TOKEN)
        except (KeyError,ValueError):return False
    def do_GET(self):
        parsed=urlparse(self.path)
        if parsed.path=='/__open':
            value=parse_qs(parsed.query).get('token',[''])[0]
            if not super().request_is_allowed() or not hmac.compare_digest(value,TOKEN):self.send_error(403);return
            self.send_response(302);self.send_header('Set-Cookie',f'pulse_session={TOKEN}; HttpOnly; SameSite=Strict; Path=/')
            self.send_header('Location','/');self.send_header('Cache-Control','no-store');self.end_headers();return
        if parsed.path=='/api/cloud-status':
            if not self.request_is_allowed():self.send_error(403);return
            self.send_json(STATUS);return
        super().do_GET()

def backup_loop():
    global STATUS
    while not STOP.is_set():
        if DIRTY.wait(2):
            DIRTY.clear()
            try:STATUS=archive(server.DB_PATH,'투자 장부')
            except Exception as error:STATUS={'status':'error','message':'iCloud 저장 대기 · '+str(error)}

if __name__=='__main__':
    ready=Path(sys.argv[1]);parent=int(sys.argv[2])
    restore_if_missing(server.DB_PATH,'투자 장부')
    server.init_db();DIRTY.set()
    host=ThreadingHTTPServer(('127.0.0.1',0),Handler)
    threading.Thread(target=backup_loop,daemon=True).start()
    def watch_parent():
        while True:
            time.sleep(2)
            if os.getppid()!=parent:
                host.shutdown();return
    threading.Thread(target=watch_parent,daemon=True).start()
    ready.write_text(json.dumps({'url':f'http://127.0.0.1:{host.server_port}/__open?token={TOKEN}'}));os.chmod(ready,0o600)
    try:host.serve_forever()
    finally:
        STOP.set();host.server_close();ready.unlink(missing_ok=True)
        try:archive(server.DB_PATH,'투자 장부')
        except Exception:pass
