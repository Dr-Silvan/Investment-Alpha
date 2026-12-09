import unittest,tempfile,sqlite3
from pathlib import Path
from cloud_archive import archive,restore_if_missing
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
            out=archive(db,'ledger',root/'cloud');(root/'cloud/ledger'/(out['sha256']+'.sqlite3')).write_bytes(b'bad')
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
