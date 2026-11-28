"""Final delta from stopped k3s OA deployment; restore only into a new staging root.

Does not stop services, switch DNS, publish desktop updates, or start production.
"""
import argparse
from contextlib import closing
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import re
import shutil
import sqlite3
import subprocess


def digest(path):
    h = hashlib.sha256()
    with Path(path).open('rb') as stream:
        while block := stream.read(8*1024*1024): h.update(block)
    return h.hexdigest()


def safe_path(value):
    if (not isinstance(value, str) or not value or value.startswith('/') or
            any(x in value for x in ['\\', ':', '\x00']) or
            any(p in ('', '.', '..') for p in value.split('/'))):
        raise ValueError('Unsafe relative path')
    return PurePosixPath(value)


def validate_stopped(deployment, pods, expected):
    if deployment['metadata']['name'] != expected or deployment['spec'].get('replicas', 1) != 0:
        raise ValueError('OA deployment must be scaled to zero before final capture')
    if deployment.get('status', {}).get('replicas', 0) or pods['items']:
        raise ValueError('OA pods have not finished terminating')


def database_evidence(path):
    with closing(sqlite3.connect('file:'+str(path)+'?mode=ro', uri=True)) as db:
        if db.execute('PRAGMA integrity_check').fetchone()[0] != 'ok':
            raise ValueError('SQLite integrity failure')
        result = {}
        for name, query in {
            'users': 'select * from users order by id',
            'roles': 'select * from roles order by id',
            'user_roles': 'select * from user_roles order by user_id,role_id',
            'project_workflows': 'select id,workflow_version from projects order by id',
        }.items():
            rows = db.execute(query).fetchall()
            result[name] = {'count':len(rows), 'sha256':hashlib.sha256(json.dumps(rows,ensure_ascii=False,default=str).encode()).hexdigest()}
        return result


def connect(mode):
    import oss2
    credentials = Path('/opt/oa-migration/oss-creds.json') if mode == 'upload' else Path('/tmp/oa-oss-creds.json')
    c = json.loads(credentials.read_text())
    assert c['prefix'] == 'migration-20261128/' and c['bucket'] == 'zhongqinoa'
    endpoint = 'https://oss-accelerate.aliyuncs.com' if mode == 'upload' else 'https://oss-cn-hangzhou-internal.aliyuncs.com'
    return oss2, oss2.Bucket(oss2.Auth(c['id'],c['secret']),endpoint,c['bucket']),c['prefix']


def stopped(context):
    def get(*args):
        return json.loads(subprocess.check_output(['k3s','kubectl',*args,'-o','json']))
    deployment = get('get','deployment',context['deployment'],'-n',context['namespace'])
    labels = deployment['spec']['selector']['matchLabels']
    selector = ','.join(k+'='+v for k,v in labels.items())
    pods = get('get','pods','-n',context['namespace'],'-l',selector)
    validate_stopped(deployment,pods,context['deployment'])


def upload(run):
    oss2,b,prefix = connect('upload')
    context = json.loads(Path('/opt/oa-migration/context.json').read_text())
    root = Path(context['data_root']).resolve(strict=True)
    stopped(context)
    # Background jobs currently live in the old pod: require their completion first.
    for key in ['precopy-complete.json','history/complete.json']:
        b.get_object(prefix+key).read()
    stage = Path('/opt/oa-migration/final') / run
    stage.mkdir(parents=True,exist_ok=True)
    snapshot = stage/'app.db'
    with closing(sqlite3.connect('file:'+str(root/'app.db')+'?mode=ro',uri=True)) as src, closing(sqlite3.connect(snapshot)) as dest:
        src.backup(dest)
    evidence = database_evidence(snapshot)
    baseline = root/'backups/migration-20261128T030550Z/legacy-project-baseline.json'
    files = [(snapshot,'app.db'),(baseline,'workflow/legacy-project-baseline.json')]
    for rel in ['asset-valuation/uploads','desktop-updates']:
        directory = root/rel
        if not directory.is_dir(): raise ValueError('Required source directory missing')
        for path in sorted(directory.rglob('*')):
            if path.is_symlink(): raise ValueError('Source symlink')
            if path.is_file(): files.append((path,path.relative_to(root).as_posix()))
    old_ledger = root/'backups/migration-20261128T030550Z/oss-manifest.jsonl'
    prior = {r['path']:r for r in map(json.loads,old_ledger.read_text().splitlines())}
    records, changed_bytes = [], 0
    budget_file = root/'backups/migration-20261128T030550Z/oss-attempted-bytes.json'
    for number,(path,relative) in enumerate(files,1):
        safe_path(relative)
        before = path.stat()
        sha = digest(path)
        old = prior.get(relative,{})
        same = old.get('sha256') == sha and old.get('bytes') == before.st_size
        key = prefix+('business/' if same else 'final/'+run+'/files/')+relative
        if same:
            if b.head_object(key).content_length != before.st_size: raise ValueError('Precopy object size changed')
        else:
            attempted = json.loads(budget_file.read_text()) + before.st_size
            if attempted > 80*1024**3: raise ValueError('Combined upload budget guard reached')
            budget_file.write_text(json.dumps(attempted))
            oss2.resumable_upload(b,key,str(path),store=oss2.ResumableStore(root=str(stage/'resume')),multipart_threshold=16*1024*1024,part_size=8*1024*1024,num_threads=4)
            changed_bytes += before.st_size
        after = path.stat()
        if (before.st_size,before.st_mtime_ns,before.st_ino) != (after.st_size,after.st_mtime_ns,after.st_ino):
            raise ValueError('Source changed during final capture')
        records.append({'path':relative,'bytes':before.st_size,'sha256':sha,'object_key':key})
        print('FINAL_SCAN',number,len(files),changed_bytes,flush=True)
    stopped(context)
    manifest = {'run':run,'records':records,'database':evidence,'count':len(records),'bytes':sum(r['bytes'] for r in records),'changed_bytes':changed_bytes}
    raw = json.dumps(manifest,ensure_ascii=False).encode()
    (stage/'manifest.json').write_bytes(raw)
    b.put_object(prefix+'final/'+run+'/manifest.json',raw)
    b.put_object(prefix+'final/'+run+'/complete.json',json.dumps({'sha256':hashlib.sha256(raw).hexdigest(),'count':len(records)}).encode())
    print('FINAL_UPLOAD_COMPLETE',len(records),changed_bytes,flush=True)


def download(run):
    oss2,b,prefix = connect('download')
    complete = json.loads(b.get_object(prefix+'final/'+run+'/complete.json').read())
    raw = b.get_object(prefix+'final/'+run+'/manifest.json').read()
    if hashlib.sha256(raw).hexdigest() != complete['sha256']: raise ValueError('Final manifest mismatch')
    manifest = json.loads(raw)
    if manifest['run'] != run or manifest['count'] != len(manifest['records']) or complete['count'] != manifest['count']:
        raise ValueError('Final inventory count mismatch')
    dest = Path('/data/oa/migration-oss/final')/run
    dest.mkdir(parents=True,exist_ok=True)
    seen,total = set(),0
    for number,record in enumerate(manifest['records'],1):
        relative = safe_path(record['path'])
        if str(relative) in seen: raise ValueError('Duplicate manifest path')
        seen.add(str(relative))
        expected_keys = [prefix+'business/'+str(relative),prefix+'final/'+run+'/files/'+str(relative)]
        if record['object_key'] not in expected_keys: raise ValueError('Unexpected object key')
        target = dest.joinpath(*relative.parts)
        if any(p.is_symlink() for p in [target,*target.parents]): raise ValueError('Target symlink')
        target.parent.mkdir(parents=True,exist_ok=True)
        candidate = Path('/data/oa/migration-oss/precopy').joinpath(*relative.parts)
        if not(target.is_file() and target.stat().st_size == record['bytes'] and digest(target)==record['sha256']):
            partial = Path(str(target)+'.partial')
            if candidate.is_file() and candidate.stat().st_size == record['bytes'] and digest(candidate)==record['sha256']:
                shutil.copyfile(candidate,partial)
            else:
                oss2.resumable_download(b,record['object_key'],str(partial),store=oss2.ResumableDownloadStore(root=str(dest.parent/'resume')),multiget_threshold=16*1024*1024,part_size=8*1024*1024,num_threads=4)
            if partial.stat().st_size!=record['bytes'] or digest(partial)!=record['sha256']: raise ValueError('Final content mismatch')
            os.chmod(partial,0o600)
            os.replace(partial,target)
        total += record['bytes']
        print('FINAL_VERIFIED',number,len(manifest['records']),total,flush=True)
    if total!=manifest['bytes'] or database_evidence(dest/'app.db')!=manifest['database']:
        raise ValueError('Final database or total mismatch')
    (dest.parent/(run+'-verified.json')).write_bytes(raw)
    print('FINAL_RESTORE_VERIFIED',manifest['count'],total,flush=True)


if __name__ == '__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('mode',choices=['upload','download'])
    parser.add_argument('--run-id',required=True)
    args=parser.parse_args()
    if not re.fullmatch(r'[a-z0-9][a-z0-9-]{1,63}',args.run_id): raise ValueError('Invalid run identifier')
    os.umask(0o077)
    (upload if args.mode=='upload' else download)(args.run_id)
