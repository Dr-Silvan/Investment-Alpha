"""SEC EDGAR data: earnings-release dates (8-K item 2.02), quarterly revenue
and EPS (XBRL company facts) and insider open-market purchases (Form 4 data sets).

Tickers map to CIKs through www.sec.gov/files/company_tickers.json, which lists
only symbols trading today, so delisted members have no CIK here; they also
have no Yahoo prices, so they drop out of the testable universe either way.

python -m edge_lab.midterm.sec earnings --tickers T.txt --out DIR
python -m edge_lab.midterm.sec facts    --tickers T.txt --out DIR
python -m edge_lab.midterm.sec insiders --start 2006 --end 2026 --out DIR
"""
import argparse
import csv
import io
import json
import time
import urllib.request
import zipfile
from pathlib import Path

UA = {'User-Agent': 'PulseDesk research script contact@example.org'}
_last = [0.0]


def get(url, tries=4):
    for attempt in range(tries):
        wait = 0.15 - (time.time() - _last[0])
        if wait > 0:
            time.sleep(wait)
        _last[0] = time.time()
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=120) as r:
                return r.read()
        except urllib.error.HTTPError as e:
            if e.code == 404:
                return None
            if attempt == tries - 1:
                raise
        except OSError:
            if attempt == tries - 1:
                raise
        time.sleep(2 ** attempt * 3)


def cik_map(cache):
    p = Path(cache) / 'company_tickers.json'
    if not p.exists():
        p.write_bytes(get('https://www.sec.gov/files/company_tickers.json'))
    data = json.loads(p.read_text())
    return {v['ticker'].upper().replace('.', '-'): int(v['cik_str']) for v in data.values()}


def pit_cik(spans_csv, purchases_csv, cache, min_share=0.1):
    """Point-in-time ticker -> [CIK]: the issuer CIKs that Form 4 filings used with
    this trading symbol while the ticker was an index member (delisted names and
    re-incorporated issuers included). CIKs under `min_share` of the filings are
    dropped (stray symbol typos). Falls back to today's SEC map, else no entry."""
    import pandas as pd
    spans = list(csv.DictReader(open(spans_csv)))
    ins = pd.read_csv(purchases_csv, usecols=['filed', 'ticker', 'issuer_cik'], dtype=str)
    ins['filed'] = pd.to_datetime(ins['filed'], format='%d-%b-%Y', errors='coerce')
    ins['ticker'] = ins['ticker'].fillna('').str.upper().str.strip().str.replace('.', '-', regex=False)
    by_t = dict(tuple(ins.groupby('ticker')))
    cur = cik_map(cache)
    out = {}
    for t in sorted({r['ticker'] for r in spans}):
        g = by_t.get(t)
        ciks = []
        if g is not None:
            m = pd.Series(False, index=g.index)
            for r in spans:
                if r['ticker'] == t:
                    m |= (g['filed'] >= r['start']) & (g['filed'] < (r['end'] or '2099'))
            c = g[m]['issuer_cik'].astype(int).value_counts(normalize=True)
            ciks = [int(k) for k, v in c.items() if v >= min_share]
        if not ciks and t in cur:
            ciks = [cur[t]]
        if ciks:
            out[t] = ciks
    return out


def _filings(block):
    keys = ('form', 'filingDate', 'acceptanceDateTime', 'items', 'reportDate', 'accessionNumber',
            'primaryDocument')
    n = len(block['form'])
    return [dict(zip(keys, (block.get(k, [''] * n)[i] for k in keys))) for i in range(n)]


def submissions(cik):
    raw = get(f'https://data.sec.gov/submissions/CIK{cik:010d}.json')
    if raw is None:
        return []
    d = json.loads(raw)
    out = _filings(d['filings']['recent'])
    for f in d['filings'].get('files', []):
        more = get(f'https://data.sec.gov/submissions/{f["name"]}')
        if more:
            out += _filings(json.loads(more))
    return out


def earnings_dates(filings):
    """8-K/8-K/A with item 2.02 -> (filing date, acceptance time UTC)."""
    rows = {(f['filingDate'], f['acceptanceDateTime'])
            for f in filings if f['form'] in ('8-K', '8-K/A') and '2.02' in (f['items'] or '')}
    return sorted(rows)


FACT_TAGS = {
    'revenue': ['Revenues', 'RevenueFromContractWithCustomerExcludingAssessedTax', 'SalesRevenueNet',
                'RevenueFromContractWithCustomerIncludingAssessedTax', 'SalesRevenueGoodsNet'],
    'eps': ['EarningsPerShareDiluted', 'EarningsPerShareBasic'],
}


def quarterly_facts(cik):
    """Quarterly (~90 day) values with the date each was first filed."""
    raw = get(f'https://data.sec.gov/api/xbrl/companyfacts/CIK{cik:010d}.json')
    if raw is None:
        return []
    gaap = json.loads(raw).get('facts', {}).get('us-gaap', {})
    out = []
    for name, tags in FACT_TAGS.items():
        seen = {}
        for tag in tags:
            for unit, vals in gaap.get(tag, {}).get('units', {}).items():
                for v in vals:
                    if not v.get('start') or v.get('form') not in ('10-Q', '10-K', '10-Q/A', '10-K/A'):
                        continue
                    days = (_d(v['end']) - _d(v['start'])).days
                    if not 80 <= days <= 100:
                        continue
                    key = v['end']
                    if key not in seen or v['filed'] < seen[key][1]:
                        seen[key] = (v['val'], v['filed'], tag)
        out += [(name, end, val, filed, tag) for end, (val, filed, tag) in sorted(seen.items())]
    return out


QUALITY_TAGS = {
    'gross_profit': ['GrossProfit'],
    'cost': ['CostOfRevenue', 'CostOfGoodsAndServicesSold', 'CostOfGoodsSold', 'CostOfGoodsAndServiceExcludingDepreciationDepletionAndAmortization'],
    'revenue': FACT_TAGS['revenue'],
}


def quality_facts(cik):
    """S10 inputs: quarterly gross profit / cost of revenue / revenue (~90-day
    periods) and total assets (instant), each with its first filing date."""
    raw = get(f'https://data.sec.gov/api/xbrl/companyfacts/CIK{cik:010d}.json')
    if raw is None:
        return []
    gaap = json.loads(raw).get('facts', {}).get('us-gaap', {})
    forms = ('10-Q', '10-K', '10-Q/A', '10-K/A')
    out = []
    for name, tags in QUALITY_TAGS.items():
        seen = {}
        for tag in tags:
            for vals in gaap.get(tag, {}).get('units', {}).values():
                for v in vals:
                    if not v.get('start') or v.get('form') not in forms:
                        continue
                    days = (_d(v['end']) - _d(v['start'])).days
                    kind = 'q' if 80 <= days <= 100 else 'fy' if 350 <= days <= 380 else None
                    if kind is None:
                        continue
                    key = (kind, v['end'])
                    if key not in seen or v['filed'] < seen[key][1]:
                        seen[key] = (v['val'], v['filed'], tag, v['start'])
        quarters = {e: x for (k, e), x in seen.items() if k == 'q'}
        # 10-K filers rarely tag Q4 on its own: Q4 = fiscal year - the three quarters inside it
        for (k, e), (val, f, t, start) in seen.items():
            if k != 'fy' or e in quarters:
                continue
            inside = [q for qe, q in quarters.items() if start < qe < e]
            if len(inside) == 3:
                quarters[e] = (val - sum(q[0] for q in inside), max([f] + [q[1] for q in inside]), t + ':Q4', None)
        out += [(name, e, x[0], x[1], x[2]) for e, x in sorted(quarters.items())]
    seen = {}
    for vals in gaap.get('Assets', {}).get('units', {}).values():
        for v in vals:
            if v.get('form') in forms and (v['end'] not in seen or v['filed'] < seen[v['end']][1]):
                seen[v['end']] = (v['val'], v['filed'], 'Assets')
    out += [('assets', e, val, f, t) for e, (val, f, t) in sorted(seen.items())]
    return out


def _d(s):
    from datetime import date
    return date.fromisoformat(s)


def insider_purchases(year, quarter, cache):
    """Open-market purchases (code P) from the quarterly Form 3/4/5 data set."""
    name = f'{year}q{quarter}_form345.zip'
    p = Path(cache) / name
    if not p.exists():
        raw = None
        for folder in ('structureddata', 'datastandardsinnovation'):  # SEC moved newer quarters (2026q2+)
            raw = get(f'https://www.sec.gov/files/{folder}/data/insider-transactions-data-sets/{name}')
            if raw is not None:
                break
        if raw is None:
            return []
        p.write_bytes(raw)
    z = zipfile.ZipFile(p)

    def table(fname):
        with z.open(fname) as f:
            return list(csv.DictReader(io.TextIOWrapper(f, 'utf-8', errors='replace'), delimiter='\t'))
    sub = {r['ACCESSION_NUMBER']: r for r in table('SUBMISSION.tsv')}
    owners = {}
    for r in table('REPORTINGOWNER.tsv'):
        owners.setdefault(r['ACCESSION_NUMBER'], []).append(r)
    out = []
    for t in table('NONDERIV_TRANS.tsv'):
        if t.get('TRANS_CODE') != 'P' or t.get('TRANS_ACQUIRED_DISP_CD') != 'A':
            continue
        s = sub.get(t['ACCESSION_NUMBER'])
        if not s or s.get('DOCUMENT_TYPE') not in ('4', '4/A'):
            continue
        own = owners.get(t['ACCESSION_NUMBER'], [{}])
        try:
            shares, price = float(t['TRANS_SHARES'] or 0), float(t['TRANS_PRICEPERSHARE'] or 0)
        except ValueError:
            continue
        out.append(dict(
            accession=t['ACCESSION_NUMBER'], filed=s.get('FILING_DATE', ''),
            trade=t.get('TRANS_DATE', ''), issuer_cik=s.get('ISSUERCIK', ''),
            ticker=(s.get('ISSUERTRADINGSYMBOL') or '').upper(),
            owner_cik=own[0].get('RPTOWNERCIK', ''), owner=own[0].get('RPTOWNERNAME', ''),
            relation=own[0].get('RPTOWNER_RELATIONSHIP', ''), title=own[0].get('RPTOWNER_TITLE', ''),
            shares=shares, price=price, value=shares * price,
            plan=(s.get('AFF10B5ONE') or '').strip()))
    return out


WORD = None
STOP = set('''about above after again against all also among and any are because been before being below
between both but can could did does doing down during each either else ever every few for from
further had has have having her here hers herself him himself his how however into its itself just
may might more most must not now off once only other our ours ourselves out over own same shall she
should since some such than that the their theirs them themselves then there these they this those
through thus too under until upon very was were what when where whether which while who whom whose
why will with within without would yet you your yours yourself yourselves per one two three including
include includes included such its company inc corporation fiscal year years form item part page table
contents annual report'''.split())


def words(raw):
    """Lower-case alphabetic word counts of an HTML or text filing."""
    import html
    import re
    from collections import Counter
    global WORD
    if WORD is None:
        WORD = re.compile(r'[a-z]{3,}')
    text = raw.decode('utf-8', errors='ignore')
    text = re.sub(r'(?is)<(script|style).*?</\1>', ' ', text)
    text = re.sub(r'(?s)<[^>]+>', ' ', text)
    text = html.unescape(text).lower()
    return Counter(w for w in WORD.findall(text) if w not in STOP)


def cosine(a, b):
    import math
    common = set(a) & set(b)
    num = sum(a[w] * b[w] for w in common)
    den = math.sqrt(sum(v * v for v in a.values())) * math.sqrt(sum(v * v for v in b.values()))
    return num / den if den else float('nan')


def tenk_similarity(cik):
    """[(filed, accepted, similarity to previous 10-K, words, prev_words)] for one company."""
    docs = sorted((f for f in submissions(cik) if f['form'] == '10-K' and f.get('primaryDocument')),
                  key=lambda f: f['filingDate'])
    out, prev = [], None
    for f in docs:
        acc = f['accessionNumber'].replace('-', '')
        raw = get(f'https://www.sec.gov/Archives/edgar/data/{cik}/{acc}/{f["primaryDocument"]}')
        if not raw:
            continue
        wc = words(raw)
        n = sum(wc.values())
        if n < 2000:  # cover page / exhibit-only filings
            continue
        if prev is not None:
            out.append((f['filingDate'], f['acceptanceDateTime'], cosine(wc, prev[0]), n, prev[1]))
        prev = (wc, n)
    return out


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('what', choices=['earnings', 'facts', 'insiders', 'tenk', 'pitcik', 'quality'])
    p.add_argument('--tickers', type=Path)
    p.add_argument('--out', required=True, type=Path)
    p.add_argument('--start', type=int, default=2006)
    p.add_argument('--end', type=int, default=2026)
    p.add_argument('--spans', type=Path, help='usable_spans.csv (pitcik)')
    p.add_argument('--cik-json', type=Path, help='pit_cik.json: fetch every (ticker, CIK) pair in it')
    a = p.parse_args(argv)
    a.out.mkdir(parents=True, exist_ok=True)
    if a.what == 'insiders':
        rows = []
        for y in range(a.start, a.end + 1):
            for q in range(1, 5):
                got = insider_purchases(y, q, a.out)
                rows += got
                print(y, q, len(got), flush=True)
        with open(a.out / 'insider_purchases.csv', 'w', newline='') as f:
            w = csv.DictWriter(f, fieldnames=list(rows[0]))
            w.writeheader()
            w.writerows(rows)
        return
    if a.what == 'pitcik':
        m = pit_cik(a.spans, a.out / 'insider_purchases.csv', a.out)
        (a.out / 'pit_cik.json').write_text(json.dumps(m))
        print(len(m), 'tickers mapped')
        return
    path = a.out / f'{a.what}.csv'
    if a.cik_json:
        # keep only rows whose CIK the point-in-time map confirms; fetch the missing pairs
        pit = json.loads(a.cik_json.read_text())
        pairs = [(t, c) for t, cs in pit.items() for c in cs]
        if path.exists():
            rows = list(csv.reader(open(path)))
            keep = [rows[0]] + [r for r in rows[1:] if r[1] and int(r[1]) in pit.get(r[0], ())]
            with open(path, 'w', newline='') as f:
                csv.writer(f).writerows(keep)
            have = {(r[0], int(r[1])) for r in keep[1:]}
            pairs = [p for p in pairs if p not in have]
        todo = pairs
    else:
        ciks = cik_map(a.out)
        tickers = [t.strip() for t in a.tickers.read_text().split() if t.strip()]
        done = set()
        if path.exists():
            done = {r['ticker'] for r in csv.DictReader(open(path))}
        todo = [(t, ciks.get(t)) for t in tickers if t not in done]
    new = not path.exists()
    with open(path, 'a', newline='') as f:
        w = csv.writer(f)
        if new:
            w.writerow({'earnings': ['ticker', 'cik', 'filed', 'accepted'],
                        'facts': ['ticker', 'cik', 'item', 'period_end', 'value', 'filed', 'tag'],
                        'quality': ['ticker', 'cik', 'item', 'period_end', 'value', 'filed', 'tag'],
                        'tenk': ['ticker', 'cik', 'filed', 'accepted', 'similarity', 'words', 'prev_words']}[a.what])
        for n, (t, cik) in enumerate(todo, 1):
            if cik is None:
                w.writerow([t] + [''] * {'earnings': 3, 'facts': 6, 'quality': 6, 'tenk': 6}[a.what])
                continue
            try:
                if a.what == 'earnings':
                    rows = earnings_dates(submissions(cik)) or [('', '')]
                    for d, acc in rows:
                        w.writerow([t, cik, d, acc])
                elif a.what == 'tenk':
                    rows = tenk_similarity(cik) or [('', '', '', '', '')]
                    for r in rows:
                        w.writerow([t, cik, *r])
                elif a.what == 'quality':
                    rows = quality_facts(cik) or [('', '', '', '', '')]
                    for r in rows:
                        w.writerow([t, cik, *r])
                else:
                    rows = quarterly_facts(cik) or [('', '', '', '', '')]
                    for r in rows:
                        w.writerow([t, cik, *r])
            except Exception as e:  # keep going; the gap is visible as a missing ticker
                print('error', t, e, flush=True)
                continue
            f.flush()
            if n % 50 == 0:
                print(n, len(todo), flush=True)


if __name__ == '__main__':
    main()
