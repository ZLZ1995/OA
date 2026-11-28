import unittest
import tempfile
import sqlite3
from contextlib import closing
from pathlib import Path
from oss_final import safe_path,validate_stopped,database_evidence


class FinalCaptureTests(unittest.TestCase):
    def test_rejects_running_or_terminating_deployment(self):
        for desired,actual,pods in [(1,1,[]),(0,1,[]),(0,0,[{'metadata':{'deletionTimestamp':'now'}}])]:
            with self.assertRaises(ValueError):
                validate_stopped({'metadata':{'name':'oa'},'spec':{'replicas':desired},'status':{'replicas':actual}}, {'items':pods}, 'oa')
        validate_stopped({'metadata':{'name':'oa'},'spec':{'replicas':0},'status':{}},{'items':[]},'oa')

    def test_rejects_wrong_workload(self):
        with self.assertRaises(ValueError):
            validate_stopped({'metadata':{'name':'other'},'spec':{'replicas':0}},{'items':[]},'oa')

    def test_paths_cannot_escape_or_alias(self):
        for name in ['',None,'../secret','/etc/passwd','x//y','./x','C:/data','a\\b','x/../y','x\x00y']:
            with self.assertRaises(ValueError):safe_path(name)
        self.assertEqual(str(safe_path('asset-valuation/uploads/test.zip')),'asset-valuation/uploads/test.zip')

    def test_database_evidence_detects_password_role_and_workflow_changes(self):
        with tempfile.TemporaryDirectory() as directory:
            path=Path(directory)/'app.db'
            with closing(sqlite3.connect(path,isolation_level=None)) as db:
                db.executescript("CREATE TABLE users(id INTEGER, password_hash TEXT); INSERT INTO users VALUES(1,'fixture'); CREATE TABLE roles(id INTEGER,code TEXT); INSERT INTO roles VALUES(1,'ADMIN'); CREATE TABLE user_roles(user_id INTEGER, role_id INTEGER); INSERT INTO user_roles VALUES(1,1); CREATE TABLE projects(id INTEGER,workflow_version TEXT); INSERT INTO projects VALUES(1,'LEGACY');")
            original=database_evidence(path)
            with closing(sqlite3.connect(path,isolation_level=None)) as db:db.execute("UPDATE users SET password_hash='changed'")
            self.assertNotEqual(database_evidence(path)['users'],original['users'])
            with closing(sqlite3.connect(path,isolation_level=None)) as db:db.execute("DELETE FROM user_roles")
            self.assertNotEqual(database_evidence(path)['user_roles'],original['user_roles'])
            with closing(sqlite3.connect(path,isolation_level=None)) as db:db.execute("UPDATE projects SET workflow_version='PARALLEL_WORKPAPER_V1'")
            self.assertNotEqual(database_evidence(path)['project_workflows'],original['project_workflows'])


if __name__=='__main__':unittest.main()
