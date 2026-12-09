"""Bounded official IR monitoring. Documents are evidence, never trading signals.
No LLM/API key. Failures and unsupported pages remain explicitly unverified.
"""
from pathlib import Path
from datetime import datetime,timezone,timedelta
from contextlib import closing
from html.parser import HTMLParser
from urllib.parse import urljoin,urlsplit,urlunsplit
import urllib.request,urllib.error,sqlite3,json,hashlib,zlib,re,time,fcntl
VERSION='official-ir-v1'
UA='PulseDesk personal research https://github.com/Dr-Silvan/Investment-Alpha'
MAX_BYTES=8_000_000

class Page(HTMLParser):
    def __init__(self):
        super().__init__();self.text=[];self.links=[];self.href=None;self.label=[];self.hidden=0
    def handle_starttag(self,tag,attrs):
        attrs=dict(attrs)
        if tag in ('script','style'):self.hidden+=1
        if tag=='a':self.href=attrs.get('href');self.label=[]
    def handle_endtag(self,tag):
        if tag in ('script','style'):self.hidden=max(0,self.hidden-1)
        if tag=='a' and self.href:
            self.links.append((self.href,' '.join(self.label)));self.href=None
    def handle_data(self,data):
        if not self.hidden:
            self.text.append(data)
            if self.href:self.label.append(data)

def parse(body):
    p=Page();p.feed(body.decode('utf-8',errors='replace'))
    return p,' '.join(' '.join(p.text).split())

def allowed(url,hosts):
    p=urlsplit(url)
    return p.scheme=='https' and p.hostname in hosts and not p.username and not p.password and p.port in (None,443)

class Redirect(urllib.request.HTTPRedirectHandler):
    def __init__(self,hosts):self.hosts=hosts
    def redirect_request(self,req,fp,code,msg,headers,newurl):
        if not allowed(newurl,self.hosts):raise ValueError('unapproved redirect host')
        return super().redirect_request(req,fp,code,msg,headers,newurl)

def fetch(url,hosts):
    if not allowed(url,hosts):raise ValueError('unapproved source')
    opener=urllib.request.build_opener(Redirect(hosts))
    with opener.open(urllib.request.Request(url,headers={'User-Agent':UA}),timeout=12) as r:
        body=r.read(MAX_BYTES+1)
        if len(body)>MAX_BYTES:raise ValueError('document too large')
        return body,r.headers.get('Content-Type',''),r.geturl()

def discover(body,base,hosts):
    page,text=parse(body);urls=[]
    for href,label in page.links:
        u=urljoin(base,href);p=urlsplit(u);u=urlunsplit((p.scheme,p.netloc,p.path,p.query,''))
        key=(label+' '+p.path).lower()
        if (allowed(u,hosts) and re.search(r'(results|earnings)',key)
            and re.search(r'(quarter|q[1-4]|fiscal|full.year)',key)
            and not re.search(r'(conference|webcast|schedule|to.report|transcript|presentation)',key)
            and u not in urls):urls.append(u)
    return urls[:4]

def connect(path):
    db=sqlite3.connect(path,timeout=30)
    db.executescript('''CREATE TABLE IF NOT EXISTS documents (
        hash TEXT PRIMARY KEY, body BLOB NOT NULL, content_type TEXT NOT NULL);
    CREATE TABLE IF NOT EXISTS observations (
        id INTEGER PRIMARY KEY, symbol TEXT NOT NULL, url TEXT NOT NULL,
        retrieved_at TEXT NOT NULL, hash TEXT, status TEXT NOT NULL, detail TEXT NOT NULL);
    CREATE INDEX IF NOT EXISTS official_lookup ON observations(symbol,retrieved_at);
    CREATE TABLE IF NOT EXISTS checks (
        id INTEGER PRIMARY KEY, symbol TEXT NOT NULL, checked_at TEXT NOT NULL, payload TEXT NOT NULL);
    PRAGMA user_version=1;''')
    return db

def record(db,symbol,url,now,body=None,ctype='',status='ok',detail=''):
    sha=hashlib.sha256(body).hexdigest() if body is not None else None
    with db:
        if body is not None:db.execute('INSERT OR IGNORE INTO documents VALUES (?,?,?)',(sha,zlib.compress(body),ctype))
        db.execute('INSERT INTO observations(symbol,url,retrieved_at,hash,status,detail) VALUES (?,?,?,?,?,?)',(symbol,url,now,sha,status,detail))
    return sha

def assess(raw,fact):
    """Compare only an explicitly reported annual/TTM EPS with matching end date.
    Quarter EPS is never compared to trailing EPS; forecasts never become verified.
    """
    from valuation_validation import number
    info=raw.get('info',{});stamp=info.get('mostRecentQuarter')
    end=datetime.fromtimestamp(stamp,timezone.utc).date().isoformat() if number(stamp) and 0<stamp<4102444800 else None
    status='period_or_basis_unverified'
    eps=fact.get('comparable_trailing_eps');stored=info.get('trailingEps')
    if end and end<fact['period_end']:status='provider_period_behind_official'
    elif end==fact['period_end'] and number(eps) and number(stored) and info.get('currency')==fact.get('currency'):
        status='reported_trailing_numeric_match' if abs(eps-stored)<=.02 else 'reported_trailing_mismatch'
    elif end==fact['period_end']:status='period_matches_ttm_not_reconciled'
    return {'status':status,'provider_period_end':end,'official_period_end':fact['period_end'],
            'official_trailing_eps':eps,'provider_trailing_eps':stored,
            'forward_basis':'unverified','fair_value_eligible':False,'valuation_signal':None}

def run(root,now=None,registry=None,fetcher=fetch,max_symbols=3):
    root=Path(root);now=now or datetime.now(timezone.utc);day=now.date().isoformat()
    folder=root/'data/valuation';folder.mkdir(parents=True,exist_ok=True)
    registry=registry or json.loads((root/'config/official_sources.json').read_text())
    from valuation_data import universe
    names,_=universe(root)
    latest=folder/'latest.json'
    providers={r['symbol']:r for r in json.loads(latest.read_text()).get('rows',[])} if latest.exists() else {}
    facts_path=root/'config/official_reviews.json'
    facts=json.loads(facts_path.read_text()) if facts_path.exists() else {}
    with (folder/'official.lock').open('a') as lock:
        try:fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        except BlockingIOError:return
        with closing(connect(folder/'official.sqlite3')) as db:
            config_body=json.dumps({'sources':registry,'reviews':facts},ensure_ascii=False,sort_keys=True).encode()
            config_hash=hashlib.sha256(config_body).hexdigest()
            with db:db.execute('INSERT OR IGNORE INTO documents VALUES (?,?,?)',(config_hash,zlib.compress(config_body),'application/json'))
            processed=0
            for symbol in sorted(names):
                previous=db.execute('SELECT checked_at FROM checks WHERE symbol=? ORDER BY id DESC LIMIT 1',(symbol,)).fetchone()
                if previous and previous[0][:10]==day:continue
                if processed>=max_symbols:break
                processed+=1
                source=registry.get(symbol)
                result={'version':VERSION,'status':'source_not_configured','fair_value_eligible':False,'checked_at':now.isoformat(),'errors':[],'configuration_hash':config_hash}
                if source:
                    hosts={urlsplit(source[k]).hostname for k in ('seed_url','index_url')}|set(source.get('allowed_hosts',[]))
                    queue=[source['index_url'],source['seed_url']];visited=set();hashes=[];release_count=0;changed=False
                    while queue and len(visited)<6:
                        url=queue.pop(0)
                        if url in visited:continue
                        visited.add(url)
                        try:
                            body,ctype,final=fetcher(url,hosts)
                            prior=db.execute("SELECT hash FROM observations WHERE symbol=? AND url=? AND status='ok' ORDER BY id DESC LIMIT 1",(symbol,url)).fetchone()
                            sha=record(db,symbol,url,now.isoformat(),body,ctype)
                            if 'html' not in ctype.lower():
                                result['errors'].append('unsupported_document_format');continue
                            _,text=parse(body)
                            if url==source['index_url']:
                                links=discover(body,final,hosts)
                                queue.extend(links)
                                if not links:result['errors'].append('discovery_empty_or_dynamic_page')
                            else:
                                if re.search(r'(earnings per|per diluted|diluted earnings|\bEPS\b)',text,re.I):
                                    release_count+=1;hashes.append(sha)
                                    result.setdefault('eps_evidence',[]).append({'document_hash':sha,'url':url,'excerpts':[text[max(0,m.start()-50):m.end()+160] for m in list(re.finditer(r'(?:GAAP|adjusted|diluted).{0,50}(?:EPS|per share)',text,re.I))[:4]],'interpretation':'unverified; excerpts can include prior periods or guidance'})
                                    if not prior or prior[0]!=sha:changed=True
                                else:result['errors'].append('earnings_text_not_found')
                        except Exception as e:
                            detail=('HTTP '+str(e.code)) if isinstance(e,urllib.error.HTTPError) else type(e).__name__
                            record(db,symbol,url,now.isoformat(),status='failed',detail=detail);result['errors'].append(detail)
                        # Polite rate limit, total timeout bounded by six requests.
                        time.sleep(.15)
                    result.update(status='needs_review' if release_count else 'unavailable',document_hashes=hashes,new_or_changed_document=changed)
                    if symbol in facts and symbol in providers:
                        row=providers[symbol]
                        result['baseline_comparison']=assess(row.get('raw',{}),facts[symbol])
                        result['baseline_review_date']=facts[symbol]['reviewed_on']
                        result['baseline_facts']=facts[symbol]
                        result['provider_observed_at']=row.get('retrieved_at')
                        result['baseline_note']='Fixed reviewed release only; new documents do not inherit its approval.'
                with db:db.execute('INSERT INTO checks(symbol,checked_at,payload) VALUES (?,?,?)',(symbol,now.isoformat(),json.dumps(result,ensure_ascii=False)))
            rows=db.execute('SELECT symbol,payload FROM checks ORDER BY id').fetchall()
            latest_checks={s:json.loads(p) for s,p in rows if s in names}
            target=folder/'official-status.tmp';target.write_text(json.dumps(latest_checks,ensure_ascii=False,indent=2));target.replace(folder/'official-status.json')
            return latest_checks

if __name__=='__main__':
    import sys
    result=run(Path(sys.argv[1]) if len(sys.argv)>1 else Path(__file__).resolve().parent)
    print(json.dumps({s:r['status'] for s,r in (result or {}).items()}))


def archive_incremental(db_path,cloud):
    """Archive new raw objects once, and append metadata batches (not full DB copies)."""
    import uuid
    db_path=Path(db_path);cloud=Path(cloud)
    if not db_path.exists():return {'status':'empty'}
    cloud.mkdir(parents=True,exist_ok=True)
    cursor_path=db_path.with_suffix('.archive-cursor.json')
    cursor=json.loads(cursor_path.read_text()) if cursor_path.exists() else {}
    # If cloud folder was removed/unavailable, rebuild the archive from local history.
    if not (cloud/cursor.get('batch','missing')).is_file():cursor={}
    def immutable(path,data):
        if path.exists():return
        temp=path.with_name('.'+uuid.uuid4().hex+'.tmp');temp.write_bytes(data);temp.replace(path)
    with closing(connect(db_path)) as db:
        db.row_factory=sqlite3.Row
        observations=[dict(r) for r in db.execute('SELECT * FROM observations WHERE id>? ORDER BY id',(cursor.get('observations',0),))]
        checks=[dict(r) for r in db.execute('SELECT * FROM checks WHERE id>? ORDER BY id',(cursor.get('checks',0),))]
        if not observations and not checks:return {'status':'unchanged'}
        hashes={r['hash'] for r in observations if r['hash']}
        hashes.update(json.loads(r['payload']).get('configuration_hash') for r in checks)
        for sha in hashes-{None}:
            row=db.execute('SELECT body,content_type FROM documents WHERE hash=?',(sha,)).fetchone()
            if row is None:raise ValueError('missing evidence object')
            if hashlib.sha256(zlib.decompress(row['body'])).hexdigest()!=sha:raise ValueError('evidence checksum mismatch')
            immutable(cloud/(sha+'.zlib'),row['body'])
            immutable(cloud/(sha+'.type.json'),json.dumps({'content_type':row['content_type']}).encode())
        body=json.dumps({'version':1,'previous_batch':cursor.get('batch'),'observations':observations,'checks':checks},ensure_ascii=False,sort_keys=True).encode()
        batch='batch-'+hashlib.sha256(body).hexdigest()+'.json'
        immutable(cloud/batch,body)
        next_cursor={'batch':batch,'observations':observations[-1]['id'] if observations else cursor.get('observations',0),'checks':checks[-1]['id'] if checks else cursor.get('checks',0)}
        temp=cursor_path.with_suffix('.tmp');temp.write_text(json.dumps(next_cursor));temp.replace(cursor_path)
    return {'status':'saved','path':str(cloud),'new_observations':len(observations),'new_checks':len(checks)}


def restore_archive(target,cloud,batch):
    """Explicit recovery of a chosen immutable batch chain; never overwrite live data."""
    target=Path(target);cloud=Path(cloud)
    if target.exists():raise FileExistsError(target)
    chain=[];seen=set()
    while batch:
        if not re.fullmatch(r'batch-[0-9a-f]{64}\.json',batch) or batch in seen:raise ValueError('invalid archive chain')
        seen.add(batch);body=(cloud/batch).read_bytes()
        if hashlib.sha256(body).hexdigest()!=batch[6:-5]:raise ValueError('batch checksum mismatch')
        payload=json.loads(body);chain.append(payload);batch=payload['previous_batch']
    temp=target.with_suffix('.restore.tmp')
    if temp.exists():raise FileExistsError(temp)
    try:
        with closing(connect(temp)) as db,db:
            for payload in reversed(chain):
                hashes={r['hash'] for r in payload['observations'] if r['hash']}
                hashes.update(json.loads(r['payload']).get('configuration_hash') for r in payload['checks'])
                for sha in hashes-{None}:
                    if not re.fullmatch('[0-9a-f]{64}',sha):raise ValueError('invalid object hash')
                    data=(cloud/(sha+'.zlib')).read_bytes()
                    if hashlib.sha256(zlib.decompress(data)).hexdigest()!=sha:raise ValueError('object checksum mismatch')
                    ctype=json.loads((cloud/(sha+'.type.json')).read_text())['content_type']
                    db.execute('INSERT OR IGNORE INTO documents VALUES (?,?,?)',(sha,data,ctype))
                for r in payload['observations']:
                    db.execute('INSERT INTO observations VALUES (?,?,?,?,?,?,?)',tuple(r[k] for k in ('id','symbol','url','retrieved_at','hash','status','detail')))
                for r in payload['checks']:
                    db.execute('INSERT INTO checks VALUES (?,?,?,?)',tuple(r[k] for k in ('id','symbol','checked_at','payload')))
            if db.execute('PRAGMA integrity_check').fetchone()[0]!='ok':raise ValueError('restore integrity check failed')
        temp.replace(target)
    finally:temp.unlink(missing_ok=True)
