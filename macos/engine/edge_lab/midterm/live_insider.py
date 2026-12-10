"""Live Form 4 open-market purchases for the insider signals (S3, S3b).

The quarterly SEC data sets used for research arrive months late, so the daily
signal reads filings directly: the EDGAR 'current filings' Atom feed for
recent days and the daily form index for gaps. Each filing's XML
ownershipDocument is turned into rows with the same columns as
sec.insider_purchases(), so the research code and the live code share one
signal function.
"""
import re
import xml.etree.ElementTree as ET

from .sec import get

FEED = ('https://www.sec.gov/cgi-bin/browse-edgar?action=getcurrent&type=4&owner=include'
        '&count=100&start={start}&output=atom')


def _t(node, path):
    x = node.find(path)
    return (x.text or '').strip() if x is not None and x.text else ''


def parse(text, accession='', filed=''):
    """Rows of open-market purchases (code P, acquired) in one Form 4."""
    m = re.search(r'<ownershipDocument>.*?</ownershipDocument>', text, re.S)
    if not m:
        return []
    doc = ET.fromstring(m.group(0))
    if _t(doc, 'documentType') not in ('4', '4/A'):
        return []
    owner = doc.find('reportingOwner')
    rel = owner.find('reportingOwnerRelationship') if owner is not None else None
    title = _t(rel, 'officerTitle') if rel is not None else ''
    relation = ','.join(k for k in ('isDirector', 'isOfficer', 'isTenPercentOwner')
                        if rel is not None and _t(rel, k).lower() in ('1', 'true'))
    plan = _t(doc, 'aff10b5One')
    rows = []
    for t in doc.iter('nonDerivativeTransaction'):
        if _t(t, 'transactionCoding/transactionCode') != 'P':
            continue
        if _t(t, 'transactionAmounts/transactionAcquiredDisposedCode/value') != 'A':
            continue
        try:
            shares = float(_t(t, 'transactionAmounts/transactionShares/value') or 0)
            price = float(_t(t, 'transactionAmounts/transactionPricePerShare/value') or 0)
        except ValueError:
            continue
        rows.append(dict(
            accession=accession, filed=filed, trade=_t(t, 'transactionDate/value'),
            issuer_cik=_t(doc, 'issuer/issuerCik').lstrip('0'),
            ticker=_t(doc, 'issuer/issuerTradingSymbol').upper(),
            owner_cik=_t(owner, 'reportingOwnerId/rptOwnerCik').lstrip('0') if owner is not None else '',
            owner=_t(owner, 'reportingOwnerId/rptOwnerName') if owner is not None else '',
            relation=relation, title=title, shares=shares, price=price, value=shares * price,
            plan='1' if plan.lower() in ('1', 'true') else ''))
    return rows


def recent_filings(pages=10):
    """(accession, filed date, .txt url) of recent Form 4 filings from the Atom feed."""
    out = []
    for p in range(pages):
        raw = get(FEED.format(start=p * 100))
        if not raw:
            break
        text = raw.decode('latin-1')
        for href, filed in re.findall(r'href="([^"]+-index\.htm)".*?<b>Filed:</b> (\d{4}-\d{2}-\d{2})',
                                      text.replace('&lt;', '<').replace('&gt;', '>'), re.S):
            acc = href.rsplit('/', 1)[1].replace('-index.htm', '')
            out.append((acc, filed, href.replace('-index.htm', '.txt')))
    return list(dict.fromkeys(out))


def fetch_purchases(pages=10, seen=()):
    rows = []
    for acc, filed, url in recent_filings(pages):
        if acc in seen:
            continue
        raw = get(url)
        if raw:
            rows += parse(raw.decode('utf-8', errors='replace'), acc, filed)
    return rows
