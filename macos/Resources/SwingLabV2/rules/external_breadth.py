"""Strict external breadth reference parser.

Uses published numeric statements, not AI opinions or an LLM API. The source
universe is reconstructed US common shares, never the NYSE contract.
"""
from datetime import datetime
from html.parser import HTMLParser
import hashlib,re

URL='https://www.thetrading.tools/advance-decline-line'


class VisibleText(HTMLParser):
    def __init__(self):super().__init__();self.skip=0;self.parts=[]
    def handle_starttag(self,tag,attrs):
        if tag in ('script','style'):self.skip+=1
    def handle_endtag(self,tag):
        if tag in ('script','style'):self.skip=max(0,self.skip-1)
    def handle_data(self,data):
        if not self.skip:self.parts.append(data)


def parse(html,expected_session,*,captured_at):
    received=datetime.fromisoformat(captured_at.replace('Z','+00:00'))
    if received.tzinfo is None:raise ValueError('Timezone required')
    parser=VisibleText();parser.feed(html);text=' '.join(' '.join(parser.parts).split())
    if 'TradeStation daily prices and dated security classifications' not in text:
        raise ValueError('Source definition missing or changed')
    match=re.search(r'As of market close on ([A-Za-z]+ \d{1,2}, \d{4}), ([\d,]+) US stocks advanced and ([\d,]+) declined .*?net advances of ([+−-]?[\d,]+)',text)
    if not match:raise ValueError('Dated closing statement missing')
    session=datetime.strptime(match[1],'%B %d, %Y').date().isoformat()
    if session!=expected_session:raise ValueError('Stale or unexpected session')
    from market_sources_v2 import session_contract
    _,close=session_contract(session)
    if received<datetime.fromisoformat(close):raise ValueError('Closing figures captured before close')
    number=lambda value:int(value.replace(',','').replace('−','-'))
    advance,decline,net=map(number,match.group(2,3,4))
    blocks=re.findall(r'Advancing ([\d,]+) Declining ([\d,]+) Unchanged ([\d,]+) A-D Line ([+−-]?[\d,]+)',text)
    if not blocks:raise ValueError('Numeric summary block missing')
    checked={tuple(map(number,b)) for b in blocks}
    if len(checked)!=1:raise ValueError('Conflicting summary blocks')
    a,d,unchanged,line=next(iter(checked))
    universe=re.search(r'across ([\d,]+) eligible common stocks',text)
    if not universe:raise ValueError('Universe size missing')
    count=number(universe[1])
    if min(a,d,unchanged)<0 or count<=0 or (a,d)!=(advance,decline) or a-d!=net or a+d+unchanged!=count:
        raise ValueError('Count arithmetic mismatch')
    return dict(status='reference_only',session=session,source_url=URL,provider='thetrading.tools',
                universe='RECONSTRUCTED_US_LISTED_COMMON_SHARES',population=count,
                advancing=a,declining=d,unchanged=unchanged,net_advances=net,
                published_ad_line=line,advance_fraction=a/count,
                availability_basis='first_observed',captured_at=captured_at,
                raw_sha256=hashlib.sha256(html.encode()).hexdigest(),
                is_official_nyse=False,operating_connected=True,
                missing_for_nyse_contract=['verified_NYSE_population','advancing_declining_volume','above_SMA50','above_SMA200','verified_summation_baseline'])


def collect(session, cache_dir=None):
    """Daily success cache; failed retrievals wait one hour before retrying."""
    import json
    from pathlib import Path
    from datetime import timezone
    from market_context import download
    now=datetime.now(timezone.utc)
    target=Path(cache_dir)/(session+'.json') if cache_dir else None
    if target and target.exists():
        try:
            cached=json.loads(target.read_text())
            age=(now-datetime.fromisoformat(cached['retrieved_at'])).total_seconds()
            if cached.get('session')==session and age>=0 and (cached.get('status')=='reference_only' or age<3600):
                return cached
        except (ValueError,KeyError,TypeError):pass
    try:
        raw=download(URL)
        received=datetime.now(timezone.utc).isoformat()
        result=parse(raw,session,captured_at=received)
        result['retrieved_at']=received
    except Exception as error:
        result=dict(status='unavailable',session=session,provider='thetrading.tools',source_url=URL,
                    reason='External reference unavailable: '+type(error).__name__,retrieved_at=datetime.now(timezone.utc).isoformat())
    if target:
        target.parent.mkdir(parents=True,exist_ok=True)
        temp=target.with_suffix('.tmp');temp.write_text(json.dumps(result,ensure_ascii=False));temp.replace(target)
    return result
