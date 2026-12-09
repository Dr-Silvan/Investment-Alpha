"""Explicit licensed-export boundary. No network, credentials or implicit clock.

Metadata is an auditable reviewer assertion, not independent certification.
Do not infer NYSE breadth from today's constituents or a personal watchlist.
"""
from copy import deepcopy
from datetime import date

CONTRACT = 'nyse-breadth-export-v1'


def observation_error(observation):
    error = definition_error(observation.get('definition'))
    if error:
        return error
    rebuilt = adapt_export(observation.get('source_export'), captured_at=observation['retrieved_at'])
    if rebuilt.get('error'):
        return rebuilt['error']
    for key in ('rows', 'definition', 'raw_sha256', 'provider', 'revision',
                'input_sha256', 'available_at', 'reported_retrieved_at', 'availability_basis'):
        if observation.get(key) != rebuilt.get(key):
            return 'BREADTH_EXPORT_BINDING_MISMATCH'
    return None


def definition_error(definition):
    if not isinstance(definition, dict) or definition.get('contract') != CONTRACT:
        return 'BREADTH_CONTRACT_MISSING'
    required = ('provider_documentation', 'rights_reference', 'reviewed_by',
                'reviewed_at', 'population_id', 'inclusions', 'exclusions',
                'membership_policy', 'volume_scope', 'price_adjustment',
                'ad_line_baseline', 'ad_volume_baseline', 'summation_method',
                'summation_baseline', 'summation_reference', 'publication_policy')
    if any(not isinstance(definition.get(k), str) or not definition[k].strip() for k in required):
        return 'BREADTH_DEFINITION_INCOMPLETE'
    if definition.get('automated_use_authorized') is not True:
        return 'BREADTH_USE_NOT_VERIFIED'
    if definition.get('membership_policy') != 'point_in_time_provider_population':
        return 'BREADTH_MEMBERSHIP_UNVERIFIED'
    if definition.get('ma_method') != 'SMA' or definition.get('above_test') != 'close_strictly_above':
        return 'BREADTH_MA_DEFINITION_UNVERIFIED'
    if definition.get('summation_baseline_kind') != 'provider_documented_level':
        return 'BREADTH_BASELINE_UNVERIFIED'
    # All components must share a documented population definition, not just
    # loosely share the exchange's name. Membership can change naturally.
    if definition.get('component_population_ids') != {
            k: definition['population_id'] for k in ('ad_line', 'ad_volume', 'above50', 'above200', 'summation')}:
        return 'BREADTH_COMPONENT_POPULATION_MISMATCH'
    try:
        from market_model import instant
        instant(definition['reviewed_at'])
    except (ValueError, TypeError):
        return 'BREADTH_REVIEW_TIME_INVALID'
    return None


def adapt_export(package, *, captured_at):
    """Normalize caller-provided export, with conservative local availability.

    Rows require eligible/member counts so zero denominators cannot be silently
    replaced by neutral percentages. Cumulative levels remain provider supplied;
    arbitrary locally seeded summation is intentionally unsupported.
    """
    from market_model import fingerprint, instant, finite
    try:
        if not isinstance(package, dict):
            raise ValueError('BREADTH_EXPORT_MALFORMED')
        definition = package.get('definition')
        error = definition_error(definition)
        if error:
            raise ValueError(error)
        capture = instant(captured_at)
        if instant(definition['reviewed_at']) > capture:
            raise ValueError('BREADTH_REVIEW_AFTER_CAPTURE')
        if any(not isinstance(package.get(k), str) or not package[k].strip()
               for k in ('provider', 'revision', 'retrieved_at')):
            raise ValueError('SOURCE_METADATA_MISSING')
        if instant(package['retrieved_at']) > capture:
            raise ValueError('BREADTH_RECEIPT_AFTER_CAPTURE')
        raw = package.get('rows')
        if not isinstance(raw, list) or not raw:
            raise ValueError('NO_OBSERVATIONS')
        rows = []
        for r in raw:
            if not isinstance(r, dict):
                raise ValueError('BREADTH_EXPORT_MALFORMED')
            date.fromisoformat(r['date'])
            if r.get('population_id') != definition['population_id']:
                raise ValueError('BREADTH_POPULATION_CHANGED')
            row = dict(date=r['date'])
            for key in ('ad_line', 'ad_volume', 'summation'):
                if not finite(r.get(key)):
                    raise ValueError('MISSING_OR_NONFINITE_VALUES')
                row[key] = r[key]
            for period in (50, 200):
                numerator, denominator = r[f'above{period}_count'], r[f'eligible{period}_count']
                if any(isinstance(v, bool) or not isinstance(v, int) for v in (numerator, denominator)):
                    raise ValueError('BREADTH_INVALID_COUNTS')
                if denominator <= 0 or not 0 <= numerator <= denominator:
                    raise ValueError('BREADTH_INVALID_COUNTS')
                row[f'above{period}'] = 100*numerator/denominator
            rows.append(row)
        if any(a['date'] >= b['date'] for a, b in zip(rows, rows[1:])):
            raise ValueError('DUPLICATE_OR_UNSORTED_DATES')
        # Retain full raw counts/definition for audit and source revision.
        return dict(series_id='Breadth', provider=package['provider'], universe='NYSE',
                    revision=package['revision'], input_sha256=fingerprint(rows), rows=rows,
                    raw_sha256=fingerprint(package), source_export=deepcopy(package),
                    definition=deepcopy(definition), population_verified=True,
                    summation_baseline_verified=True, available_at=captured_at,
                    retrieved_at=captured_at, reported_retrieved_at=package['retrieved_at'],
                    availability_basis='first_observed',
                    verification='reviewer_assertion_not_independent_certification')
    except (ValueError, TypeError, KeyError, OverflowError) as error:
        return dict(error=str(error) if isinstance(error, ValueError) else 'BREADTH_EXPORT_MALFORMED')
