"""Separate local research DB. No migration of operating signal/ledger databases."""
import json
import sqlite3
from pathlib import Path
from datetime import datetime, timezone
from .core import digest

SCHEMA=1

class Store:
    def __init__(self,path):
        self.path=Path(path)
        self.path.parent.mkdir(parents=True,exist_ok=True)
        self.db=sqlite3.connect(self.path)
        version=self.db.execute('PRAGMA user_version').fetchone()[0]
        if version not in (0,SCHEMA):
            self.db.close();raise ValueError('unsupported schema; explicit migration required')
        if version==0:
            # Even an existing unversioned file is backed up before schema mutation.
            if self.db.execute("SELECT count(*) FROM sqlite_master WHERE type='table'").fetchone()[0]:
                self.backup()
            with self.db:
                self.db.execute('CREATE TABLE IF NOT EXISTS snapshots (ticker TEXT, session TEXT, config TEXT, input_hash TEXT, payload TEXT NOT NULL, PRIMARY KEY(ticker,session,config,input_hash))')
                self.db.execute('CREATE TABLE IF NOT EXISTS research_outcomes (episode TEXT, stage INTEGER, policy TEXT, payload TEXT NOT NULL, PRIMARY KEY(episode,stage,policy))')
                self.db.execute('PRAGMA user_version=1')
    def backup(self):
        target=self.path.with_name(self.path.name+'.backup-'+datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%f'))
        dest=sqlite3.connect(target)
        try:self.db.backup(dest)
        finally:dest.close()
        return target
    def save(self,ticker,session,config,input_payload,analysis):
        text=json.dumps(analysis,sort_keys=True,allow_nan=False)
        key=(ticker,session,config,digest(input_payload))
        old=self.db.execute('SELECT payload FROM snapshots WHERE ticker=? AND session=? AND config=? AND input_hash=?',key).fetchone()
        if old:
            if old[0]!=text:raise ValueError('non-deterministic result for identical inputs')
            return False
        with self.db:self.db.execute('INSERT INTO snapshots VALUES (?,?,?,?,?)',(*key,text))
        return True
    def close(self):self.db.close()
