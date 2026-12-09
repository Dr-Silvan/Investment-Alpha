"""Explicit-path independent archive. Does not open or migrate the live DB."""
from contextlib import closing
import json
from pathlib import Path
import sqlite3

from source_evidence_v2 import check_digest, validate_evidence
from market_model import fingerprint


def save(path, source, payload):
    check_digest(source, 'source_snapshot_id')
    validate_evidence(payload)
    if payload['source']['source_snapshot_id'] != source['source_snapshot_id']:
        raise ValueError('ANALYSIS_SOURCE_MISMATCH')
    if payload['source'] != {k: v for k, v in source.items() if k != 'bars'}:
        raise ValueError('ANALYSIS_SOURCE_METADATA_MISMATCH')
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(path, timeout=2)) as db:
        db.executescript('''
            CREATE TABLE IF NOT EXISTS sources(source_id TEXT PRIMARY KEY,payload TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS analyses(analysis_key TEXT PRIMARY KEY,event_key TEXT NOT NULL,origin TEXT NOT NULL,payload TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS first_live(event_key TEXT PRIMARY KEY,analysis_key TEXT NOT NULL);
        ''')
        db.execute('BEGIN IMMEDIATE')
        key = payload['event_key']
        # Retries never attach new calculations or revised prices to the first
        # live observation, even if its rules/input versions later change.
        if payload['origin'] == 'live_detection':
            row = db.execute('SELECT a.payload FROM first_live f JOIN analyses a USING(analysis_key) WHERE f.event_key=?', (key,)).fetchone()
            if row:
                db.rollback()
                return validate_evidence(json.loads(row[0]))
        analysis_key = fingerprint({k: payload.get(k) for k in ('event_key', 'origin', 'rules_version',
                                  'source_contract_version', 'input_revision', 'market_snapshot_id')} |
                                  {'source_snapshot_id': source['source_snapshot_id']})
        db.execute('INSERT OR IGNORE INTO sources VALUES (?,?)', (source['source_snapshot_id'], json.dumps(source, ensure_ascii=False, allow_nan=False)))
        db.execute('INSERT OR IGNORE INTO analyses VALUES (?,?,?,?)', (analysis_key, key, payload['origin'], json.dumps(payload, ensure_ascii=False, allow_nan=False)))
        if payload['origin'] == 'live_detection':
            db.execute('INSERT INTO first_live VALUES (?,?)', (key, analysis_key))
        db.commit()
        return validate_evidence(json.loads(db.execute('SELECT payload FROM analyses WHERE analysis_key=?', (analysis_key,)).fetchone()[0]))


def read_live(path, event_key):
    path = Path(path).resolve()
    if not path.exists():
        return None
    with closing(sqlite3.connect(path.as_uri()+'?mode=ro', uri=True, timeout=1)) as db:
        row = db.execute('SELECT a.payload FROM first_live f JOIN analyses a USING(analysis_key) WHERE f.event_key=?', (event_key,)).fetchone()
        return validate_evidence(json.loads(row[0])) if row else None
