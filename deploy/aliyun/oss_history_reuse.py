"""Preserve historical TAR bytes exactly, reusing already copied file payloads."""
import argparse
import gzip
import hashlib
import json
import os
from pathlib import Path
import tarfile
import time

CHUNK=8*1024*1024


def digest(path):
    h=hashlib.sha256()
    with Path(path).open('rb') as stream:
        while block:=stream.read(CHUNK):h.update(block)
    return h.hexdigest()


def recipe_for_tar(path, known, store_literal):
    """Partition the complete original byte stream; never extract TAR members."""
    path=Path(path)
    before=path.stat()
    sizes={size for size,_ in known}
    candidates=[]
    with tarfile.open(path,'r:') as archive:
        for member in archive:
            if member.isfile() and not member.issparse() and member.size in sizes and member.size>=1024*1024:
                candidates.append((member.offset_data,member.size))
    candidates.sort()
    segments=[]
    whole=hashlib.sha256()
    reused=0
    with path.open('rb') as stream:
        def literal(start,length,update_whole=True):
            stream.seek(start)
            left=length
            while left:
                block=stream.read(min(CHUNK,left))
                if not block:raise ValueError('Truncated TAR gap')
                if update_whole:whole.update(block)
                sha=hashlib.sha256(block).hexdigest()
                key=store_literal(sha,gzip.compress(block,compresslevel=1,mtime=0))
                segments.append({'kind':'gzip','key':key,'bytes':len(block),'sha256':sha})
                left-=len(block)
        position=0
        for start,length in candidates:
            if start<position or start+length>before.st_size:raise ValueError('Overlapping TAR payload')
            literal(position,start-position)
            stream.seek(start)
            h=hashlib.sha256();left=length
            while left:
                block=stream.read(min(CHUNK,left))
                if not block:raise ValueError('Truncated TAR payload')
                h.update(block);whole.update(block);left-=len(block)
            sha=h.hexdigest()
            existing=known.get((length,sha))
            if existing:
                segments.append({'kind':'business','path':existing,'bytes':length,'sha256':sha})
                reused+=length
            else:literal(start,length,False)
            position=start+length
        literal(position,before.st_size-position)
    after=path.stat()
    if (before.st_size,before.st_mtime_ns,before.st_ino)!=(after.st_size,after.st_mtime_ns,after.st_ino):
        raise ValueError('Historical TAR changed')
    assert sum(s['bytes'] for s in segments)==before.st_size
    return {'bytes':before.st_size,'sha256':whole.hexdigest(),'reused_bytes':reused,'segments':segments}


def reconstruct(recipe,target,read_segment):
    target=Path(target)
    if target.exists() and target.stat().st_size==recipe['bytes'] and digest(target)==recipe['sha256']:
        return
    target.parent.mkdir(parents=True,exist_ok=True)
    partial=Path(str(target)+'.partial')
    whole=hashlib.sha256();total=0
    with partial.open('wb') as out:
        for segment in recipe['segments']:
            h=hashlib.sha256();size=0
            for block in read_segment(segment):
                h.update(block);whole.update(block);size+=len(block);out.write(block)
            if size!=segment['bytes'] or h.hexdigest()!=segment['sha256']:
                raise ValueError('Historical segment mismatch')
            total+=size
        out.flush();os.fsync(out.fileno())
    if total!=recipe['bytes'] or whole.hexdigest()!=recipe['sha256']:
        raise ValueError('Historical whole-file mismatch')
    os.replace(partial,target)


def safe_relative(value):
    if not isinstance(value,str) or not value or any(c in value for c in ['\\',':','\0']) or any(p in ('','..','.') for p in value.split('/')):
        raise ValueError('Unsafe archive path')
    return value


def run(mode):
    import oss2
    import fcntl
    os.umask(0o077)
    lock=open('/tmp/oa-history-reuse-'+mode+'.lock','w')
    fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
    creds=Path('/opt/oa-migration/oss-creds.json') if mode=='upload' else Path('/tmp/oa-oss-creds.json')
    c=json.loads(creds.read_text());prefix=c['prefix']
    assert prefix=='migration-20261128/' and c['bucket']=='zhongqinoa'
    b=oss2.Bucket(oss2.Auth(c['id'],c['secret']),'https://oss-accelerate.aliyuncs.com' if mode=='upload' else 'https://oss-cn-hangzhou-internal.aliyuncs.com',c['bucket'])
    def get(key):return json.loads(b.get_object(prefix+key).read())
    def progress(status):
        print(status,flush=True)
        b.put_object(prefix+'progress/history-'+mode+'.json',json.dumps({'time':time.time(),'status':status}).encode())
    def wait(key):
        while True:
            try:return get(key)
            except oss2.exceptions.NoSuchKey:time.sleep(20)
    if mode=='upload':
        progress('WAITING_FOR_BUSINESS_PRECOPY_REUSE')
        wait('precopy-complete.json')
        context=json.loads(Path('/opt/oa-migration/context.json').read_text())
        data=Path(context['data_root'])
        state=data/'backups/migration-20261128T030550Z'
        known={}
        for line in (state/'oss-manifest.jsonl').read_text().splitlines():
            r=json.loads(line)
            known[(r['bytes'],r['sha256'])]=safe_relative(r['path'])
        root=data/'backups/workpaper-release-20261029'
        records=[];uploaded=0
        def store_literal(sha,compressed):
            nonlocal uploaded
            key='history-reuse/chunks/'+sha+'.gz'
            try:
                b.head_object(prefix+key)
                return key
            except oss2.exceptions.NoSuchKey:pass
            budget=state/'oss-attempted-bytes.json'
            attempted=json.loads(budget.read_text())+len(compressed)
            if attempted>80*1024**3:raise ValueError('Upload budget guard')
            budget.write_text(json.dumps(attempted))
            b.put_object(prefix+key,compressed)
            uploaded+=len(compressed)
            return key
        progress('SCANNING_HISTORY_FOR_IDENTICAL_PAYLOADS')
        for path in sorted(root.rglob('*')):
            if path.is_symlink():raise ValueError('Historical source symlink')
            if not path.is_file():continue
            relative=safe_relative(path.relative_to(root).as_posix())
            if path.suffix=='.tar':
                recipe=recipe_for_tar(path,known,store_literal)
            else:
                raw=path.read_bytes()
                if len(raw)>32*1024*1024:raise ValueError('Unexpected large non-TAR history file')
                sha=hashlib.sha256(raw).hexdigest()
                recipe={'bytes':len(raw),'sha256':sha,'reused_bytes':0,'segments':[{'kind':'gzip','key':store_literal(sha,gzip.compress(raw,compresslevel=1,mtime=0)),'bytes':len(raw),'sha256':sha}]}
            records.append({'path':relative,'recipe':recipe})
            progress('HISTORY_INDEXED %s reused=%s transmitted=%s'%(len(records),sum(r['recipe']['reused_bytes'] for r in records),uploaded))
        result={'format':'exact-tar-reuse-v1','records':records,'bytes':sum(r['recipe']['bytes'] for r in records),'transmitted_bytes':uploaded}
        b.put_object(prefix+'history/complete.json',json.dumps(result).encode())
        (Path('/opt/oa-migration')/'history-reuse-manifest.json').write_text(json.dumps(result))
        progress('COMPLETE_REUSE %s %s transmitted=%s'%(len(records),result['bytes'],uploaded))
    else:
        progress('WAITING_FOR_EXACT_HISTORY_RECIPE')
        manifest=wait('history/complete.json')
        if manifest['format']!='exact-tar-reuse-v1':raise ValueError('Unexpected historical format')
        dest=Path('/data/oa/history-backups/workpaper-release-20261029')
        def read_segment(segment):
            if segment['kind']=='gzip':
                key=segment['key']
                if not key.startswith('history-reuse/chunks/') or '/' in key[len('history-reuse/chunks/'):]:raise ValueError('Unexpected chunk key')
                raw=gzip.decompress(b.get_object(prefix+key).read())
                if len(raw)>32*1024*1024:raise ValueError('Unexpected chunk length')
                yield raw
            elif segment['kind']=='business':
                relative=safe_relative(segment['path'])
                local=Path('/data/oa/migration-oss/precopy')/relative
                if local.is_file():
                    with local.open('rb') as stream:
                        while block:=stream.read(CHUNK):yield block
                else:
                    stream=b.get_object(prefix+'business/'+relative)
                    while block:=stream.read(CHUNK):yield block
            else:raise ValueError('Unknown historical segment')
        total=0
        for i,record in enumerate(manifest['records'],1):
            target=dest/safe_relative(record['path'])
            if any(p.is_symlink() for p in [target,*target.parents]):raise ValueError('Target symlink')
            reconstruct(record['recipe'],target,read_segment)
            total+=record['recipe']['bytes']
            progress('HISTORY_EXACT_VERIFIED %s/%s %s'%(i,len(manifest['records']),total))
        if total!=manifest['bytes']:raise ValueError('History total mismatch')
        (dest.parent/'verified-manifest.json').write_text(json.dumps(manifest))
        progress('COMPLETE_VERIFIED_REUSE %s %s'%(len(manifest['records']),total))


if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('mode',choices=['upload','download']);args=parser.parse_args()
    run(args.mode)
