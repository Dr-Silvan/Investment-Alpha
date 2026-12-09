"""Offline source/availability adapter. No implicit IO, timestamps or live writes."""
from copy import deepcopy
from dataclasses import asdict
from functools import lru_cache
import re

from engine import Bar, calculate
from market_model import fingerprint, instant, presentation
from supplemental_v2 import analyze, group_summary

CONTRACT = 'source-availability-v1.1'
ORIGINS = ('live_detection', 'manual_reanalysis', 'historical_replay')


@lru_cache(maxsize=16)
def calendar_contract(first, session):
    """Explicit XNYS calendar, matching the existing US daily engine convention."""
    import exchange_calendars as xcals
    calendar = xcals.get_calendar('XNYS', start=first, end=f'{int(session[:4])+1}-12-31')
    if not calendar.is_session(session):
        raise ValueError('NOT_A_COMPLETED_SESSION_DATE')
    sessions = [s.date().isoformat() for s in calendar.sessions_in_range(calendar.first_session, session)]
    return tuple(sessions), calendar.session_close(session).to_pydatetime().isoformat()


def stock_source(saved, symbol, session, *, asof, captured_at, sessions, closed_at):
    """Normalize a legacy saved price snapshot without inventing published times.

    Raw metadata may be incomplete: return an auditable missing result, not a
    successful indicator. Historical download time never becomes pivot time.
    """
    if not re.fullmatch(r'[A-Z][A-Z0-9.-]{0,19}', symbol):
        raise ValueError('INVALID_SYMBOL')
    now, close, captured = instant(asof), instant(closed_at), instant(captured_at)
    if not sessions or sessions[-1] != session or any(a >= b for a, b in zip(sessions, sessions[1:])):
        raise ValueError('INVALID_SESSION_CONTRACT')
    source = dict(contract_version=CONTRACT, symbol=symbol, session=session,
                  asof=asof, captured_at=captured_at, closed_at=closed_at, status='missing', reason_codes=[],
                  bars=[], break_before=[], missing_sessions=[])
    try:
        metadata = saved['metadata']
        if not isinstance(metadata, dict):
            raise ValueError('SOURCE_METADATA_MISSING')
        if metadata.get('symbol') != symbol:
            raise ValueError('SOURCE_SYMBOL_MISMATCH')
        if any(not isinstance(metadata.get(k), str) or not metadata[k].strip()
               for k in ('provider', 'adjustment', 'retrieved_utc')):
            raise ValueError('SOURCE_METADATA_MISSING')
        received = instant(metadata['retrieved_utc'])
        source.update(provider=metadata['provider'], adjustment_basis=metadata['adjustment'],
                      retrieved_at=metadata['retrieved_utc'], available_at=captured_at,
                      availability_basis='local_version_capture',
                      receipt_version_verification='legacy_received_time_not_bound_to_original_price_hash',
                      feed_parity='verified' if metadata.get('feed_parity') == 'verified' else 'unverified')
        if close > now:
            raise ValueError('SESSION_NOT_CLOSED')
        if received > now or captured > now:
            raise ValueError('SOURCE_NOT_AVAILABLE_ASOF')
        if captured < received:
            raise ValueError('CAPTURE_BEFORE_RETRIEVAL')
        # Future rows are never part of an as-of calculation or its input hash.
        rows = [r for r in saved['bars'] if r['date'] <= session]
        bars = [Bar(**r) for r in rows]
        calculate(bars)
        if not bars:
            raise ValueError('NO_SOURCE_BARS')
        source.update(input_revision=fingerprint([asdict(b) for b in bars]),
                      first_session=bars[0].date, observation_session=bars[-1].date)
        if bars[-1].date != session:
            source.update(status='stale', reason_codes=['SOURCE_SESSION_STALE'])
        else:
            if received < close:
                raise ValueError('FINAL_BAR_RECEIVED_BEFORE_CLOSE')
            positions = {d: i for i, d in enumerate(sessions)}
            if any(b.date not in positions for b in bars):
                raise ValueError('SOURCE_CALENDAR_MISMATCH')
            expected = sessions[positions[bars[0].date]:]
            present = {b.date for b in bars}
            missing = [d for d in expected if d not in present]
            breaks = [b.date for a, b in zip(bars, bars[1:]) if positions[b.date] > positions[a.date]+1]
            source.update(status='partial' if missing else 'valid', bars=[asdict(b) for b in bars],
                          missing_sessions=missing, break_before=breaks,
                          reason_codes=['SOURCE_HISTORY_GAP'] if missing else [])
    except (ValueError, KeyError, TypeError, OverflowError) as error:
        code = str(error) if isinstance(error, ValueError) else 'SOURCE_METADATA_OR_ROWS_INVALID'
        source.update(status='missing', bars=[], reason_codes=[code])
    source['source_snapshot_id'] = fingerprint(source)
    return source


def check_digest(value, field):
    if fingerprint({k: v for k, v in value.items() if k != field}) != value.get(field):
        raise ValueError('SNAPSHOT_HASH_MISMATCH')


def evidence(source, event_key, *, origin, computed_at, market=None):
    """Bind indicator result to exact source, decision time, origin and revision."""
    check_digest(source, 'source_snapshot_id')
    if origin not in ORIGINS:
        raise ValueError('INVALID_EVIDENCE_ORIGIN')
    symbol, session, kind = event_key.split('|')
    if symbol != source['symbol'] or session != source['session'] or kind not in ('BUY_CANDIDATE', 'SUSPICION_STARTED'):
        raise ValueError('EVENT_SOURCE_MISMATCH')
    if instant(computed_at) < instant(source['asof']):
        raise ValueError('COMPUTED_BEFORE_DECISION_TIME')
    valid = source['status'] in ('valid', 'partial')
    result = analyze([Bar(**r) for r in source['bars']], break_before=source['break_before'], asof=session) if valid else analyze([])
    if not valid:
        for item in result['indicators']:
            item.update(status='stale' if source['status'] == 'stale' else 'missing',
                        state=None, reason_codes=list(source['reason_codes']))
        result['groups'] = group_summary(result['indicators'])
    result['quality']['provisional'] = [x for x in result['quality']['provisional'] if x != 'SOURCE_AVAILABILITY_NOT_VALIDATED']
    if source.get('feed_parity') != 'verified':
        result['quality']['provisional'].append('PRICE_FEED_PARITY_UNVERIFIED')
    result['quality']['provisional'].append('LEGACY_RECEIPT_VERSION_UNVERIFIED')
    result['quality']['source'] = list(source['reason_codes'])
    result['quality']['stale'] = [i['name'] for i in result['indicators'] if i['status'] == 'stale']
    result['quality']['missing'] = [i['name'] for i in result['indicators'] if i['status'] == 'missing']
    market_payload = None
    market_reason = []
    known_at = source.get('available_at') if valid else None
    if market:
        try:
            presentation(market)
            if market['session'] != session:
                raise ValueError('MARKET_SESSION_MISMATCH')
            if market['origin'] != origin:
                raise ValueError('MARKET_ORIGIN_MISMATCH')
            if instant(market['asof']) > instant(source['asof']):
                raise ValueError('MARKET_NOT_AVAILABLE_ASOF')
            market_payload = deepcopy(market)
            if known_at and instant(market['asof']) > instant(known_at):
                known_at = market['asof']
        except (ValueError, KeyError, TypeError) as error:
            market_reason = [str(error) if isinstance(error, ValueError) else 'MARKET_INVALID']
    else:
        market_reason = ['MARKET_NOT_ATTACHED']
    result.update(event_key=event_key, session=session, origin=origin, computed_at=computed_at,
                  asof=source['asof'], known_at=known_at, source_contract_version=CONTRACT,
                  source={k: deepcopy(v) for k, v in source.items() if k != 'bars'},
                  market=market_payload or {}, market_snapshot_id=market_payload['snapshot_id'] if market_payload else None,
                  market_reason_codes=market_reason,
                  input_revision=source.get('input_revision'),
                  historical_availability='local_version_capture_only_original_receipt_not_verified')
    result['analysis_id'] = fingerprint(result)
    return result


def validate_evidence(payload):
    """Reject altered content, renamed origins, event keys or source bindings."""
    check_digest(payload, 'analysis_id')
    if payload.get('source_contract_version') != CONTRACT:
        raise ValueError('SOURCE_CONTRACT_MISMATCH')
    if payload.get('origin') not in ORIGINS:
        raise ValueError('INVALID_EVIDENCE_ORIGIN')
    parts = payload['event_key'].split('|')
    if len(parts) != 3 or parts[:2] != [payload['source']['symbol'], payload['session']]:
        raise ValueError('EVENT_SOURCE_MISMATCH')
    if parts[2] not in ('BUY_CANDIDATE', 'SUSPICION_STARTED'):
        raise ValueError('EVENT_SOURCE_MISMATCH')
    if payload['source']['asof'] != payload['asof'] or payload['source']['session'] != payload['session']:
        raise ValueError('SOURCE_DECISION_MISMATCH')
    if payload['input_revision'] != payload['source'].get('input_revision'):
        raise ValueError('INPUT_REVISION_MISMATCH')
    if instant(payload['computed_at']) < instant(payload['asof']):
        raise ValueError('COMPUTED_BEFORE_DECISION_TIME')
    if payload.get('known_at') and instant(payload['known_at']) > instant(payload['asof']):
        raise ValueError('EVIDENCE_NOT_AVAILABLE_ASOF')
    if payload.get('market'):
        presentation(payload['market'])
        if (payload['market']['session'] != payload['session'] or payload['market']['origin'] != payload['origin']
                or instant(payload['market']['asof']) > instant(payload['asof'])
                or payload['market_snapshot_id'] != payload['market']['snapshot_id']):
            raise ValueError('MARKET_BINDING_MISMATCH')
    return payload
