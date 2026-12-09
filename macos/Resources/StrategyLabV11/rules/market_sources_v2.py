"""Bounded public-feed adapters and explicit offline market report command.

No scheduler, credentials, stock DB, notifications or production installation.
"""
import argparse
import csv
from datetime import datetime, timezone
import io
import json
from pathlib import Path
import re
import subprocess
import sys
import time
from zoneinfo import ZoneInfo

from market_context import download, parse_pcr_page, VIX_URL
from market_model import build, fingerprint


def wrap(name, rows, *, provider, universe, provisional=False, raw_sha256=None):
    observed = datetime.now(timezone.utc).isoformat()
    return dict(series_id=name, rows=rows, provider=provider, universe=universe,
                revision=fingerprint(rows), input_sha256=fingerprint(rows), raw_sha256=raw_sha256,
                available_at=observed, retrieved_at=observed, availability_basis='first_observed',
                provisional=provisional)


def parse_spx(text, session):
    data = json.loads(text)['chart']['result'][0]
    q = data['indicators']['quote'][0]
    rows = []
    for i, stamp in enumerate(data['timestamp']):
        day = datetime.fromtimestamp(stamp, ZoneInfo('America/New_York')).date().isoformat()
        if day <= session:
            rows.append(dict(date=day, **{k: q[k][i] for k in ('high', 'low', 'close')}))
    return rows[-325:]


def parse_vix(text, session):
    rows = []
    for row in csv.DictReader(io.StringIO(text)):
        day = datetime.strptime(row['DATE'], '%m/%d/%Y').date().isoformat()
        if day <= session:
            rows.append(dict(date=day, close=float(row['CLOSE'])))
    return rows[-21:]


def parse_pcr(text, session):
    # Preserve the actual selected date; an old published report is stale,
    # not a value for the requested date and not a neutral market opinion.
    pieces = []
    for match in re.finditer(r'self\.__next_f\.push\((.*?)\)</script>', text):
        part = json.loads(match.group(1))
        if isinstance(part, list) and len(part) > 1 and isinstance(part[1], str):
            pieces.append(part[1])
    stream = ''.join(pieces)
    index = stream.index('"optionsData"')
    start = stream.rfind('{"data":', 0, index)
    data = json.JSONDecoder().raw_decode(stream[start:])[0]['data']
    if data is None:
        raise ValueError('PCR_DATE_RESPONSE_EMPTY')
    if 'optionsData' not in data:
        raise ValueError('PCR_SCHEMA_CHANGED')
    if data['optionsData'] is None:
        raise ValueError('PCR_DATE_RESPONSE_EMPTY')
    if not isinstance(data['optionsData'], dict):
        raise ValueError('PCR_SCHEMA_CHANGED')
    selected = data['selectedDate']
    if not isinstance(selected, str):
        raise ValueError('PCR_DATE_RESPONSE_EMPTY')
    if selected > session:
        raise ValueError('PCR_FUTURE_SESSION')
    parsed = parse_pcr_page(text, selected)
    return [dict(date=selected, total_put_call=parsed['value'])]


def fetch_pcr(session):
    """Current date first; only the exact previous XNYS session may be a reference.

    An empty date page is not proof of a publication schedule. Record the
    response condition separately from network/schema failures.
    """
    import hashlib
    base = 'https://www.cboe.com/markets/us/options/market-statistics/daily'
    attempts = []

    def read(url, requested, label):
        raw = download(url)
        rows = parse_pcr(raw, requested)
        observation = wrap('PCR', rows, provider='Cboe official TOTAL PUT/CALL daily page',
                           universe='CBOE_TOTAL_OPTIONS', raw_sha256=hashlib.sha256(raw.encode()).hexdigest())
        observation.update(source_url=url, requested_session=session,
                           publication_schedule='fixed_release_time_not_verified')
        attempts.append(dict(query=label, status='received', observation_session=rows[-1]['date']))
        return observation

    try:
        current = read(base+'?dt='+session, session, 'requested_session')
        if current['rows'][-1]['date'] == session:
            current['query_audit'] = attempts
            return current
        cause = 'PCR_REQUEST_RETURNED_OLDER_DATE'
    except Exception as error:
        cause = 'PCR_DATE_RESPONSE_EMPTY' if str(error) == 'PCR_DATE_RESPONSE_EMPTY' else (
            'PCR_RESPONSE_PARSE_FAILED' if isinstance(error, (ValueError, KeyError, TypeError, IndexError)) else 'PCR_FETCH_FAILED')
        attempts.append(dict(query='requested_session', status=cause))
    sessions, _ = session_contract(session)
    previous = sessions[-2]
    # The normal latest page is independently checked, avoiding a hard-coded
    # assumption that PCR is always published T+1. Historical requests may need
    # an explicit previous-date page if latest is newer than the requested date.
    for url, label in ((base, 'official_latest'), (base+'?dt='+previous, 'previous_session')):
        try:
            observation = read(url, session, label)
            reported = observation['rows'][-1]['date']
            if reported == session:
                observation['query_audit'] = attempts
                return observation
            if reported == previous:
                observation.update(fallback_policy='previous_session_reference',
                                   fallback_reason=cause, query_audit=attempts)
                return observation
            attempts[-1]['status'] = 'TOO_OLD_FOR_PREVIOUS_SESSION_REFERENCE'
        except Exception as error:
            attempts.append(dict(query=label, status='LOOKUP_FAILED_'+type(error).__name__))
    return dict(error=cause, query_audit=attempts,
                publication_schedule='fixed_release_time_not_verified')


def fetch_price_proxy(session):
    """Whole ETF history only; never splice ETF prices into the index."""
    import hashlib
    from market_model import validate
    sessions,closed=session_contract(session);attempts=[]
    for symbol in ('SPY','VOO','IVV'):
        url=f'https://query1.finance.yahoo.com/v8/finance/chart/{symbol}?range=2y&interval=1d'
        try:
            raw=download(url)
            observation=wrap(symbol,parse_spx(raw,session),provider=f'Yahoo public chart {symbol} ETF (experimental)',
                             universe=symbol,provisional=True,raw_sha256=hashlib.sha256(raw.encode()).hexdigest())
            observation.update(source_url=url,role='SP500_PRICE_TREND_PROXY_NOT_INDEX_OR_BREADTH')
            checked=validate(symbol,observation,session,datetime.now(timezone.utc),datetime.fromisoformat(closed),sessions)
            attempts.append(dict(symbol=symbol,status=checked['status'],reasons=checked['reason_codes']))
            if checked['status'] in ('valid','provisional'):
                observation['query_audit']=attempts;return observation
        except Exception as error:attempts.append(dict(symbol=symbol,status='FETCH_OR_PARSE_FAILED_'+type(error).__name__))
    return dict(error='PROXY_NOT_AVAILABLE',query_audit=attempts)


def fetch(name, session):
    import hashlib
    if name == 'PCR':
        return fetch_pcr(session)
    if name == 'PriceProxy':
        return fetch_price_proxy(session)
    urls = {'SPX': 'https://query1.finance.yahoo.com/v8/finance/chart/%5EGSPC?range=2y&interval=1d',
            'VIX': VIX_URL,
            'PCR': 'https://www.cboe.com/markets/us/options/market-statistics/daily/?dt=' + session}
    providers = {'SPX': 'Yahoo public chart ^GSPC (experimental)',
                 'VIX': 'Cboe official daily VIX CSV', 'PCR': 'Cboe official TOTAL PUT/CALL daily page'}
    universes = {'SPX': 'SPX', 'VIX': 'CBOE_VIX', 'PCR': 'CBOE_TOTAL_OPTIONS'}
    parsers = {'SPX': parse_spx, 'VIX': parse_vix, 'PCR': parse_pcr}
    # Two attempts at most; the parent enforces a hard wall-clock deadline.
    for attempt in range(2):
        try:
            raw = download(urls[name])
            result = wrap(name, parsers[name](raw, session), provider=providers[name],
                          universe=universes[name], provisional=name == 'SPX',
                          raw_sha256=hashlib.sha256(raw.encode()).hexdigest())
            result['attempts'] = attempt + 1
            return result
        except Exception as error:
            code = str(error) if str(error) in ('PCR_DATE_RESPONSE_EMPTY', 'PCR_FUTURE_SESSION') else 'FETCH_OR_PARSE_FAILED_' + type(error).__name__
    return dict(error=code, attempts=2)


def fetch_all(session, *, provider_timeout=20, total_timeout=30, reference_cache=None):
    """Isolated child processes: timed-out IO cannot keep the caller alive."""
    deadline = time.monotonic() + total_timeout
    wall_deadline = time.time() + total_timeout
    running = {}
    result = {'Breadth': dict(error='VERIFIED_NYSE_BREADTH_SOURCE_NOT_CONNECTED')}
    try:
        for name in ('SPX', 'VIX', 'PCR', 'PriceProxy') + (('ExternalBreadth',) if reference_cache else ()):
            started = time.monotonic()
            wall_started = time.time()
            try:
                p = subprocess.Popen([sys.executable, '-B', str(Path(__file__).resolve()),
                                      '--fetch-one', name, '--session', session] + (['--reference-cache',str(reference_cache)] if name=='ExternalBreadth' else []),
                                     stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
            except OSError:
                result[name] = dict(error='FETCH_PROCESS_START_FAILED')
                continue
            running[name] = (p, started, wall_started)
        for name, (process, started, wall_started) in running.items():
            # A result already completed by its deadline is still acceptable
            # when another provider was the first one awaited.
            remaining = min(deadline, started + provider_timeout) - time.monotonic()
            try:
                out, _ = process.communicate(timeout=max(0, remaining))
                if process.returncode != 0:
                    raise ValueError('FETCH_PROCESS_FAILED')
                received = json.loads(out)
                if received.get('retrieved_at') and datetime.fromisoformat(received['retrieved_at']).timestamp() > min(wall_deadline, wall_started + provider_timeout):
                    received = dict(error='FETCH_DEADLINE_EXCEEDED')
                result[name] = received
            except subprocess.TimeoutExpired:
                process.kill(); process.communicate()
                result[name] = dict(error='FETCH_DEADLINE_EXCEEDED')
            except (ValueError, TypeError):
                result[name] = dict(error='FETCH_PROCESS_FAILED')
    finally:
        for process, _, _ in running.values():
            if process.poll() is None:
                process.kill()
            process.communicate()
    return result


def session_contract(session):
    import exchange_calendars as xcals
    year = int(session[:4])
    calendar = xcals.get_calendar('XNYS', start=f'{year-3}-01-01', end=f'{year+1}-12-31')
    if not calendar.is_session(session):
        raise ValueError('NOT_A_US_EQUITY_SESSION')
    sessions = [s.date().isoformat() for s in calendar.sessions_in_range(calendar.first_session, session)][-400:]
    return sessions, calendar.session_close(session).to_pydatetime().isoformat()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--session', required=True)
    parser.add_argument('--fetch-one', choices=('SPX', 'VIX', 'PCR','PriceProxy','ExternalBreadth'))
    parser.add_argument('--reference-cache')
    parser.add_argument('--refresh', action='store_true')
    parser.add_argument('--observations', type=Path)
    parser.add_argument('--breadth-export', type=Path,
                        help='Explicit authorized NYSE export; captured now, never backdated')
    parser.add_argument('--output', type=Path)
    parser.add_argument('--asof')
    args = parser.parse_args()
    if args.fetch_one=='ExternalBreadth':
        from external_breadth import collect
        print(json.dumps(collect(args.session,args.reference_cache)));return
    if args.fetch_one:
        print(json.dumps(fetch(args.fetch_one, args.session), allow_nan=False)); return
    if args.refresh == bool(args.observations):
        parser.error('Choose either --refresh or --observations')
    if args.refresh and args.asof:
        parser.error('Live retrieval cannot be backdated with --asof')
    if args.breadth_export and args.asof:
        parser.error('New breadth export capture cannot be backdated with --asof')
    sessions, closed_at = session_contract(args.session)
    now = datetime.now(timezone.utc)
    if args.refresh and datetime.fromisoformat(closed_at) > now:
        observations = {}
    else:
        observations = fetch_all(args.session) if args.refresh else json.loads(args.observations.read_text())
    if args.breadth_export:
        from breadth_source_v2 import adapt_export
        observations['Breadth'] = adapt_export(json.loads(args.breadth_export.read_text()),
                            captured_at=datetime.now(timezone.utc).isoformat())
    snapshot = build(args.session, asof=args.asof or datetime.now(timezone.utc).isoformat(),
                     closed_at=closed_at, sessions=sessions, observations=observations,
                     origin='manual_reanalysis')
    if args.output:
        # This command is development-only; never accept an arbitrary live root.
        allowed = Path(__file__).resolve().parent.parent / 'mac_app/build'
        output = args.output.resolve()
        if allowed.resolve() not in output.parents:
            parser.error('Output must be inside this project mac_app/build')
        output.mkdir(parents=True, exist_ok=True)
        receipt = dict(snapshot=snapshot, observations=observations)
        destination = output / (snapshot['snapshot_id'] + '.json')
        with destination.open('x') as f:
            f.write(json.dumps(receipt, ensure_ascii=False, indent=2, allow_nan=False))
        print(destination)
    print(snapshot['summary'])


if __name__ == '__main__':
    main()
