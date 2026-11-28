"""One-off staged OSS copy. Never starts production or replaces the live database."""
import os, sys, json, time, hashlib, pathlib, sqlite3, fcntl
from concurrent.futures import ThreadPoolExecutor, as_completed
sys.path.insert(0, '/tmp/oa-oss-lib')
import oss2
os.umask(0o077)
C = json.load(open('/tmp/oa-oss-creds.json'))
P = C['prefix']
BASE = pathlib.Path('/data/backups/migration-20261128T030550Z')
DEST = pathlib.Path('/data/oa/migration-oss/precopy')
MODE = sys.argv[1]
ENDPOINT = 'https://oss-cn-hangzhou-internal.aliyuncs.com' if MODE == 'download' else 'https://oss-accelerate.aliyuncs.com'
B = oss2.Bucket(oss2.Auth(C['id'], C['secret']), ENDPOINT, C['bucket'], connect_timeout=60)
def digest(p):
 h=hashlib.sha256()
 with p.open('rb') as f:
  while b:=f.read(8*1024*1024): h.update(b)
 return h.hexdigest()
def token(rel): return hashlib.sha256(rel.encode()).hexdigest()
def safe(rel):
 p=pathlib.PurePosixPath(rel)
 if not rel or p.is_absolute() or '..' in p.parts or chr(92) in rel: raise ValueError('Unsafe relative path')
 return p

def upload():
 lock=open(BASE/'oss-upload.lock','w'); fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
 snap=BASE/'oss-precopy.db'
 with sqlite3.connect('file:/data/app.db?mode=ro',uri=True) as src, sqlite3.connect(snap) as dst:
  src.backup(dst)
  if dst.execute('PRAGMA integrity_check').fetchone()[0]!='ok':raise RuntimeError('Database integrity')
 files=[(snap,'app.db'),(BASE/'legacy-project-baseline.json','workflow/legacy-project-baseline.json')]
 for root,prefix in [(pathlib.Path('/data/asset-valuation/uploads'),'asset-valuation/uploads'),(pathlib.Path('/data/desktop-updates'),'desktop-updates')]:
  if not root.is_dir():raise RuntimeError('Missing source directory')
  for path in sorted(root.rglob('*')):
   if path.is_symlink():raise RuntimeError('Source symlink')
   if path.is_file():files.append((path,prefix+'/'+path.relative_to(root).as_posix()))
 index=[{'path':r,'bytes':p.stat().st_size,'mtime_ns':p.stat().st_mtime_ns} for p,r in files]
 B.put_object(P+'precopy-index.json',json.dumps(index).encode())
 print('START',len(files),sum(x['bytes'] for x in index),flush=True)
 total=0; started=time.monotonic()
 for i,(path,rel) in enumerate(files,1):
  safe(rel); st=path.stat(); key=P+'business/'+rel; marker=P+'records/'+token(rel)+'.json'
  sha=digest(path)
  record={'path':rel,'bytes':st.st_size,'mtime_ns':st.st_mtime_ns,'sha256':sha}
  already=False
  try:
   prior=json.loads(B.get_object(marker).read())
   already=prior==record and B.head_object(key).content_length==st.st_size
  except oss2.exceptions.NoSuchKey:pass
  if not already:
   budget_file=BASE/'oss-attempted-bytes.json'
   attempted=json.loads(budget_file.read_text()) if budget_file.exists() else 0
   attempted+=st.st_size
   if attempted>80*1024**3:raise RuntimeError('Transfer budget guard reached')
   budget_file.write_text(json.dumps(attempted))
   oss2.resumable_upload(B,key,str(path),store=oss2.ResumableStore(root=str(BASE/'oss-resume')),multipart_threshold=16*1024*1024,part_size=8*1024*1024,num_threads=4)
   end=path.stat()
   if (end.st_size,end.st_mtime_ns,end.st_ino)!=(st.st_size,st.st_mtime_ns,st.st_ino):raise RuntimeError('Source changed; rerun before final switch')
   B.put_object(marker,json.dumps(record).encode())
  total+=st.st_size
  with (BASE/'oss-manifest.jsonl').open('a') as out:out.write(json.dumps(record)+'\n')
  print('PROGRESS',i,len(files),total,round(time.monotonic()-started),flush=True)
 B.put_object(P+'precopy-complete.json',json.dumps({'count':len(files),'bytes':total,'index_sha256':hashlib.sha256(json.dumps(index).encode()).hexdigest()}).encode())
 print('COMPLETE',len(files),total,flush=True)

def download():
 DEST.mkdir(parents=True,exist_ok=True)
 lock=open(DEST.parent/'oss-download.lock','w');fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
 while True:
  try:index=json.loads(B.get_object(P+'precopy-index.json').read());break
  except oss2.exceptions.NoSuchKey:time.sleep(10)
 done=set(); started=time.monotonic();total=0
 while len(done)<len(index):
  pending=0
  for item in index:
   rel=item['path'];safe(rel)
   if rel in done:continue
   try:r=json.loads(B.get_object(P+'records/'+token(rel)+'.json').read())
   except oss2.exceptions.NoSuchKey:pending+=1;continue
   if r['path']!=rel or r['bytes']!=item['bytes'] or r['mtime_ns']!=item['mtime_ns']:pending+=1;continue
   target=DEST.joinpath(*safe(rel).parts)
   target.parent.mkdir(parents=True,exist_ok=True)
   if any(x.is_symlink() for x in [target,*target.parents]):raise ValueError('Target symlink')
   if not(target.exists() and target.stat().st_size==r['bytes'] and digest(target)==r['sha256']):
    partial=pathlib.Path(str(target)+'.oss-partial')
    oss2.resumable_download(B,P+'business/'+rel,str(partial),store=oss2.ResumableDownloadStore(root=str(DEST.parent/'resume')),multiget_threshold=16*1024*1024,part_size=8*1024*1024,num_threads=4)
    if partial.stat().st_size!=r['bytes'] or digest(partial)!=r['sha256']:raise ValueError('Hash mismatch')
    os.chmod(partial,0o600);os.replace(partial,target)
   done.add(rel);total+=r['bytes']
   with (DEST.parent/'verified-manifest.jsonl').open('a') as out:out.write(json.dumps(r)+'\n')
   print('VERIFIED',len(done),len(index),total,round(time.monotonic()-started),flush=True)
  if len(done)<len(index):print('WAITING',pending,flush=True);time.sleep(15)
 while True:
  try:completion=json.loads(B.get_object(P+'precopy-complete.json').read());break
  except oss2.exceptions.NoSuchKey:time.sleep(10)
 if completion['count']!=len(done) or completion['bytes']!=total:raise ValueError('Completion mismatch')
 with sqlite3.connect('file:'+str(DEST/'app.db')+'?mode=ro',uri=True) as db:
  if db.execute('PRAGMA integrity_check').fetchone()[0]!='ok':raise ValueError('Restored database integrity')
 print('COMPLETE_VERIFIED',len(done),total,flush=True)

if __name__=='__main__':
 try:
  if MODE=='upload':upload()
  elif MODE=='download':download()
  else:raise ValueError('Invalid mode')
 except Exception as e:
  print('FAILED',type(e).__name__,getattr(e,'status',''),getattr(e,'code',''),flush=True)
  raise SystemExit(1)
