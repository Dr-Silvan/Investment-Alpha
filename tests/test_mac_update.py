import importlib.util,sqlite3,tempfile,unittest,subprocess
from pathlib import Path
from unittest.mock import patch

class MacUpdateTests(unittest.TestCase):
    def exercise(self,fail=False):
        spec=importlib.util.spec_from_file_location('update',Path(__file__).parents[1]/'macos/update.py')
        update=importlib.util.module_from_spec(spec);spec.loader.exec_module(update)
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);base=root/'support';app=root/'Applications/주식 관측소.app';package=root/'package'
            app.mkdir(parents=True);(app/'binary').write_text('old')
            for path,text in [('engine/.venv/bin/python',''),('investment/.venv/bin/python',''),('engine/code.py','old'),('engine/auto_config.json','preserve'),('engine/data/notifications/worker.lock','')]:
                p=base/path;p.parent.mkdir(parents=True,exist_ok=True);p.write_text(text)
            db=base/'engine/data/notifications/delivery.sqlite3'
            with sqlite3.connect(db) as con:con.execute('create table saved(x)');con.execute('insert into saved values(7)')
            for path,text in [('주식 관측소.app/binary','new'),('engine/code.py','new'),('ledger/web/theme.css','new')]:
                p=package/path;p.parent.mkdir(parents=True,exist_ok=True);p.write_text(text)
            def run(args,**kwargs):
                if fail and 'import auto_notify, control_cli, cloud_archive' in args:raise RuntimeError('simulated import failure')
                return subprocess.CompletedProcess(args,1 if '/usr/bin/pgrep' in args else 0)
            with patch.object(update,'BASE',base),patch.object(update,'APP',app),patch.object(update,'PACKAGE',package),patch.object(update,'validate_package'),patch.object(update.subprocess,'run',side_effect=run),patch.object(update.sys,'argv',['update.py']),patch.object(update.sys,'platform','darwin'),patch.object(update.os,'geteuid',return_value=501):
                if fail:
                    with self.assertRaises(RuntimeError):update.main()
                else:update.main()
            self.assertEqual((app/'binary').read_text(),'old' if fail else 'new')
            self.assertEqual((base/'engine/code.py').read_text(),'old' if fail else 'new')
            self.assertEqual((base/'engine/auto_config.json').read_text(),'preserve')
            with sqlite3.connect(db) as con:self.assertEqual(con.execute('select x from saved').fetchone()[0],7)
            self.assertEqual(len(list((base/'update-backups').glob('*/databases/engine/data/notifications/delivery.sqlite3'))),1)
    def test_update_preserves_records_and_configuration(self):self.exercise()
    def test_failure_restores_code(self):self.exercise(True)
