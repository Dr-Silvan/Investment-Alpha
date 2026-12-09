import unittest,tempfile,sqlite3
from pathlib import Path
import json
from unittest.mock import patch
import cloud_archive
from cloud_archive import archive,restore_if_missing,archive_observatory
class CloudArchiveTests(unittest.TestCase):
    def test_snapshot_restore_and_no_overwrite_existing(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);db=root/'a.db';cloud=root/'cloud'
            with sqlite3.connect(db) as c:c.execute('CREATE TABLE test(v)');c.execute('INSERT INTO test VALUES (7)')
            result=archive(db,'ledger',cloud);self.assertEqual(result['status'],'saved')
            target=root/'restored.db';self.assertTrue(restore_if_missing(target,'ledger',cloud))
            with sqlite3.connect(target) as c:self.assertEqual(c.execute('SELECT v FROM test').fetchone()[0],7)
            self.assertFalse(restore_if_missing(target,'ledger',cloud))
            self.assertEqual(archive(db,'ledger',cloud)['sha256'],result['sha256'])
    def test_corrupt_snapshot_refuses_restore(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);db=root/'a.db'
            with sqlite3.connect(db) as c:c.execute('CREATE TABLE test(v)')
            out=archive(db,'ledger',root/'cloud');(root/'cloud/ledger'/(out['sha256']+'.sqlite3.gz')).write_bytes(__import__('gzip').compress(b'bad'))
            with self.assertRaises(ValueError):restore_if_missing(root/'b.db','ledger',root/'cloud')
            self.assertFalse((root/'b.db').exists())

    def test_strategy_compression_and_restore(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);db=root/'a.db'
            with sqlite3.connect(db) as c:c.execute('CREATE TABLE test(v)');c.execute('INSERT INTO test VALUES (42)')
            out=archive(db,'전략 성과 기록',root/'archive')
            self.assertTrue((Path(out['path'])/(out['sha256']+'.sqlite3.gz')).exists())
            target=root/'restored.db'
            self.assertTrue(restore_if_missing(target,'전략 성과 기록',root/'archive'))
            with sqlite3.connect(target) as c:self.assertEqual(c.execute('SELECT v FROM test').fetchone()[0],42)

    def test_keeps_only_newest_three_snapshots(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);db=root/'a.db';shas=[]
            with sqlite3.connect(db) as c:c.execute('CREATE TABLE test(v)')
            for v in range(5):
                with sqlite3.connect(db) as c:c.execute('INSERT INTO test VALUES (?)',(v,))
                out=archive(db,'관측 기록',root/'archives');shas.append(out['sha256'])
                folder=Path(out['path'])
                for m in folder.glob('*.json'):
                    data=json.loads(m.read_text())
                    if data['sha256']==out['sha256']:data['created_at']=f'2026-12-0{v+1}T00:00:00+00:00';m.write_text(json.dumps(data))
            archive(db,'관측 기록',root/'archives')
            self.assertEqual({p.name.split('.')[0] for p in folder.iterdir()},set(shas[-3:]))
            self.assertEqual(len(list(folder.glob('*.sqlite3.gz'))),3)
            target=root/'restored.db';self.assertTrue(restore_if_missing(target,'관측 기록',root/'archives'))
            with sqlite3.connect(target) as c:self.assertEqual(c.execute('SELECT count(*) FROM test').fetchone()[0],5)

    def test_observatory_writes_only_to_local_base(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)/'engine';base=Path(tmp)/'archives';legacy=Path(tmp)/'icloud'
            (root/'data/notifications').mkdir(parents=True)
            with sqlite3.connect(root/'data/notifications/delivery.sqlite3') as c:c.execute('CREATE TABLE test(v)')
            with patch.object(cloud_archive,'LEGACY_CLOUD',legacy):
                result=archive_observatory(root,base)
            self.assertEqual(result['관측 기록']['status'],'saved')
            self.assertTrue(Path(result['관측 기록']['path']).is_relative_to(base))
            self.assertFalse(legacy.exists())

    def test_restore_falls_back_to_former_icloud_folder(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);db=root/'a.db';legacy=root/'icloud';local=root/'local'
            with sqlite3.connect(db) as c:c.execute('CREATE TABLE test(v)');c.execute('INSERT INTO test VALUES (9)')
            archive(db,'관측 기록',legacy)
            with patch.object(cloud_archive,'LOCAL',local),patch.object(cloud_archive,'LEGACY_CLOUD',legacy):
                self.assertTrue(restore_if_missing(root/'r.db','관측 기록',local))

    def test_ledger_keeps_thirty_snapshots(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);db=root/'a.db'
            with sqlite3.connect(db) as c:c.execute('CREATE TABLE test(v)')
            for v in range(32):
                with sqlite3.connect(db) as c:c.execute('INSERT INTO test VALUES (?)',(v,))
                out=archive(db,'투자 장부',root/'archives')
            self.assertEqual(len(list(Path(out['path']).glob('*.sqlite3.gz'))),30)
