import json
from pathlib import Path
import sqlite3
import tempfile
import unittest
from production_backup import backup

class BackupTests(unittest.TestCase):
    def fixture(self,root):
        source=root/'source';source.mkdir()
        with sqlite3.connect(source/'app.db') as db:
            db.execute('create table evidence(value text)');db.execute("insert into evidence values ('original')")
        for name in ['asset-valuation/uploads','desktop-updates','workflow']:(source/name).mkdir(parents=True)
        (source/'asset-valuation/uploads/evidence.zip').write_bytes(b'original attachment')
        return source

    def test_restore_and_deduplicate(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);source=self.fixture(root);dest=root/'backup'
            backup(source,dest);backup(source,dest)
            self.assertEqual(len(list((dest/'objects').iterdir())),1)
            latest=Path((dest/'latest-verified').read_text())
            self.assertTrue((latest/'VERIFIED').is_file())
            with sqlite3.connect(latest/'restore-check/app.db') as db:self.assertEqual(db.execute('select value from evidence').fetchone()[0],'original')

    def test_corrupt_object_not_accepted(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);source=self.fixture(root);dest=root/'backup'
            backup(source,dest);previous=(dest/'latest-verified').read_text()
            next((dest/'objects').iterdir()).write_bytes(b'corrupt')
            with self.assertRaises(ValueError):backup(source,dest)
            self.assertEqual((dest/'latest-verified').read_text(),previous)

if __name__=='__main__':unittest.main()
