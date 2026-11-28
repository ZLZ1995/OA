"""Local content-addressed OA backups with SQLite online backup and readback.

No retention deletion. Offsite upload requires a separately configured destination.
"""
from contextlib import closing
from datetime import datetime,timezone
import fcntl
import hashlib
import json
import os
from pathlib import Path
import shutil
import sqlite3

def digest(path):
    h=hashlib.sha256()
    with path.open('rb') as stream:
        while block:=stream.read(8*1024*1024):h.update(block)
    return h.hexdigest()

def backup(source=Path('/data/oa/production'),root=Path('/data/oa/backups/production')):
    os.umask(0o077);root.mkdir(parents=True,exist_ok=True)
    with (root/'backup.lock').open('w') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        stamp=datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ')
        target=root/'sets'/stamp;target.mkdir(parents=True)
        with closing(sqlite3.connect('file:'+str(source/'app.db')+'?mode=ro',uri=True)) as src, closing(sqlite3.connect(target/'app.db')) as dst:
            src.backup(dst)
            assert dst.execute('pragma integrity_check').fetchone()[0]=='ok'
        records=[];objects=root/'objects';objects.mkdir(exist_ok=True)
        for directory in ['asset-valuation/uploads','desktop-updates','workflow']:
            if not (source/directory).is_dir():raise ValueError('Missing required directory')
            for path in sorted((source/directory).rglob('*')):
                if path.is_symlink():raise ValueError('Unexpected source symlink')
                if not path.is_file():continue
                before=path.stat();sha=digest(path);dest=objects/sha
                if not dest.exists():
                    tmp=objects/(sha+'.partial');shutil.copyfile(path,tmp)
                    if digest(tmp)!=sha:raise ValueError('Source changed during backup')
                    os.replace(tmp,dest)
                elif dest.stat().st_size!=before.st_size or digest(dest)!=sha:raise ValueError('Backup object mismatch')
                after=path.stat()
                if (before.st_size,before.st_mtime_ns)!=(after.st_size,after.st_mtime_ns):raise ValueError('Source changed during backup')
                records.append({'path':path.relative_to(source).as_posix(),'bytes':before.st_size,'sha256':sha})
        result={'time':stamp,'database_sha256':digest(target/'app.db'),'files':records,'count':len(records),'bytes':sum(r['bytes'] for r in records)}
        (target/'manifest.json').write_text(json.dumps(result))
        # Exercise restoration without mounting or changing the production database.
        restore=target/'restore-check';restore.mkdir()
        shutil.copyfile(target/'app.db',restore/'app.db')
        with closing(sqlite3.connect(restore/'app.db')) as db:assert db.execute('pragma integrity_check').fetchone()[0]=='ok'
        for row in sorted(records,key=lambda r:r['bytes'])[:5]:
            dest=restore/row['sha256'];shutil.copyfile(objects/row['sha256'],dest)
            assert digest(dest)==row['sha256']
        (target/'VERIFIED').write_text('SQLite restore and attachment readback passed\n')
        temp=root/'latest-verified.tmp';temp.write_text(str(target));os.replace(temp,root/'latest-verified')
        print('BACKUP_AND_RESTORE_VERIFIED',len(records),result['bytes'],flush=True)

if __name__=='__main__':backup()
