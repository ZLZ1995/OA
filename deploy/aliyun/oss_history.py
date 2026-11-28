"""Save the separately inventoried historical backups after business precopy."""
import sys, os, json, pathlib, time, hashlib, fcntl
sys.path.insert(0, '/tmp/oa-oss-lib')
import oss2
os.umask(0o077)
C = json.load(open('/tmp/oa-oss-creds.json'))
MODE = sys.argv[1]
P = C['prefix']
B = oss2.Bucket(oss2.Auth(C['id'], C['secret']), 'https://oss-accelerate.aliyuncs.com' if MODE == 'upload' else 'https://oss-cn-hangzhou-internal.aliyuncs.com', C['bucket'])
SOURCE = pathlib.Path('/data/backups/workpaper-release-20261029')
DEST = pathlib.Path('/data/oa/history-backups/workpaper-release-20261029')

def sha(path):
    result = hashlib.sha256()
    with path.open('rb') as stream:
        while block := stream.read(8*1024*1024): result.update(block)
    return result.hexdigest()

def get(key): return json.loads(B.get_object(P+key).read())
def put(key, value): B.put_object(P+key, json.dumps(value).encode())
def wait(key):
    while True:
        try: return get(key)
        except oss2.exceptions.NoSuchKey: time.sleep(30)

def progress(line):
    print(line, flush=True)
    put('progress/history-'+MODE+'.json', {'time':time.time(),'status':line})

def run():
    lock = open('/tmp/oa-history-'+MODE+'.lock','w')
    fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    if MODE == 'upload':
        progress('WAITING_FOR_BUSINESS_PRECOPY')
        wait('precopy-complete.json')
        if not SOURCE.is_dir(): raise ValueError('Missing historical backup directory')
        files = sorted(SOURCE.rglob('*'))
        if any(p.is_symlink() for p in files): raise ValueError('Historical source symlink')
        files = [p for p in files if p.is_file()]
        total_bytes = sum(p.stat().st_size for p in files)
        if not files or total_bytes > 25*1024**3: raise ValueError('Unexpected historical backup size')
        records = []
        budget = pathlib.Path('/data/backups/migration-20261128T030550Z/oss-attempted-bytes.json')
        for i, path in enumerate(files, 1):
            st = path.stat()
            rel = path.relative_to(SOURCE).as_posix()
            record = {'path':rel, 'bytes':st.st_size, 'sha256':sha(path)}
            key = 'history/files/'+rel
            marker = 'history/records/'+hashlib.sha256(rel.encode()).hexdigest()+'.json'
            already = False
            try: already = get(marker) == record and B.head_object(P+key).content_length == st.st_size
            except oss2.exceptions.NoSuchKey: pass
            if not already:
                attempted = json.loads(budget.read_text()) + st.st_size
                if attempted > 80*1024**3: raise ValueError('Combined upload budget guard')
                budget.write_text(json.dumps(attempted))
                oss2.resumable_upload(B, P+key, str(path), store=oss2.ResumableStore(root='/tmp/oa-history-resume'), multipart_threshold=16*1024*1024, part_size=8*1024*1024, num_threads=4)
                end = path.stat()
                if (st.st_size,st.st_mtime_ns,st.st_ino) != (end.st_size,end.st_mtime_ns,end.st_ino): raise ValueError('Historical backup changed')
                put(marker, record)
            records.append(record)
            progress('UPLOADED %s/%s %s' % (i,len(files),sum(r['bytes'] for r in records)))
        put('history/complete.json', {'records':records,'bytes':total_bytes})
        progress('COMPLETE %s %s' % (len(records),total_bytes))
    elif MODE == 'download':
        progress('WAITING_FOR_HISTORY_UPLOAD')
        manifest = wait('history/complete.json')
        total = 0
        for i,r in enumerate(manifest['records'],1):
            rel = pathlib.PurePosixPath(r['path'])
            if not r['path'] or rel.is_absolute() or '..' in rel.parts or chr(92) in r['path']: raise ValueError('Unsafe history path')
            target = DEST.joinpath(*rel.parts)
            if any(p.is_symlink() for p in [target,*target.parents]): raise ValueError('Target symlink')
            target.parent.mkdir(parents=True,exist_ok=True)
            if not (target.is_file() and target.stat().st_size == r['bytes'] and sha(target) == r['sha256']):
                partial = pathlib.Path(str(target)+'.partial')
                oss2.resumable_download(B,P+'history/files/'+r['path'],str(partial),store=oss2.ResumableDownloadStore(root='/tmp/oa-history-resume'),multiget_threshold=16*1024*1024,part_size=8*1024*1024,num_threads=4)
                if partial.stat().st_size != r['bytes'] or sha(partial) != r['sha256']: raise ValueError('Historical SHA mismatch')
                os.replace(partial,target)
            total += r['bytes']
            progress('VERIFIED %s/%s %s' % (i,len(manifest['records']),total))
        if total != manifest['bytes']: raise ValueError('History total mismatch')
        (DEST.parent/'verified-manifest.json').write_text(json.dumps(manifest))
        progress('COMPLETE_VERIFIED %s %s' % (len(manifest['records']),total))
    else: raise ValueError('Invalid mode')

if __name__ == '__main__':
    try: run()
    except Exception as error:
        try: progress('FAILED '+type(error).__name__)
        except Exception: pass
        raise SystemExit(1)
