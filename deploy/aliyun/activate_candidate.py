"""Install verified final data and start loopback-only production containers.

Public maintenance page remains in place. Never auto-roll back an opened writer.
"""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import time
import urllib.request

def main():
    os.umask(0o077)
    sys.path.insert(0,'/data/oa/migration-oss')
    import oss_final
    run='cutover-20261128'
    base=Path('/data/oa/migration-oss/final')
    manifest=json.loads((base/(run+'-verified.json')).read_text())
    source=base/run
    assert oss_final.database_evidence(source/'app.db')==manifest['database']
    for r in manifest['records']:
        file=source/str(oss_final.safe_path(r['path']))
        assert file.stat().st_size==r['bytes'] and oss_final.digest(file)==r['sha256']
    config=Path('/opt/oa/deployment/compose.production.candidate.json')
    cfg=json.loads(config.read_text())
    assert cfg['services']['backend']['image']=='oa-backend:2ea7d90'
    assert cfg['services']['frontend']['image']=='oa-frontend:2ea7d90'
    assert all(port.startswith('127.0.0.1:') for v in cfg['services'].values() for port in v.get('ports',[]))
    backup=Path('/data/oa/migration-oss/pre-activation-'+run)
    backup.mkdir()
    dest=Path('/data/oa/production')
    if (dest/'app.db').exists():raise RuntimeError('Production database already exists; refuse overwrite')
    if dest.exists():dest.rename(backup/'production-before')
    shutil.copytree(source,dest)
    env=Path('/etc/oa/production.env')
    shutil.copy2(env,backup/'production.env.before')
    shutil.copy2('/etc/oa/production.env.candidate',env);env.chmod(0o600)
    live=Path('/opt/oa/deployment/compose.production.json')
    if live.exists():shutil.copy2(live,backup/'compose.production.json.before')
    shutil.copy2(config,live)
    compose=['docker','compose','-p','oa-production','-f',str(live)]
    subprocess.run(compose+['config','--quiet'],check=True)
    subprocess.run(compose+['up','-d','--wait','--wait-timeout','180'],check=True)
    for port in [18091,18090]:
        with urllib.request.urlopen('http://127.0.0.1:'+str(port)+'/',timeout=15) as resp:assert resp.status==200
    assert oss_final.database_evidence(dest/'app.db')==manifest['database']
    (backup/'internal-start-verified.json').write_text(json.dumps({'run':run,'count':manifest['count'],'bytes':manifest['bytes'],'verified_at':time.time()}))
    print('PRODUCTION_INTERNAL_VERIFIED',manifest['count'],manifest['bytes'],flush=True)

if __name__=='__main__':main()
