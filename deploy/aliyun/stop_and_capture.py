"""Drain the identified OA Service, stop its deployment, capture final delta.

Run only after precopy and history restore verification. Does not open new writes.
"""
import importlib.util
import json
import os
from pathlib import Path
import subprocess
import time

def main():
    os.umask(0o077)
    root=Path('/opt/oa-migration')
    ctx=json.loads((root/'context.json').read_text())
    spec=importlib.util.spec_from_file_location('final',root/'oss_final.py')
    final=importlib.util.module_from_spec(spec);spec.loader.exec_module(final)
    _,bucket,prefix=final.connect('upload')
    for name,expected in [('target','COMPLETE_VERIFIED'),('history-download','COMPLETE_VERIFIED_REUSE')]:
        data=json.loads(bucket.get_object(prefix+'progress/'+name+'.json').read())
        status=data.get('status','') or '\n'.join(data.get('lines',[]))
        if expected not in status:raise RuntimeError('Restore gate not met: '+name)
    ns=ctx['namespace'];dep=ctx['deployment']
    def kubectl(*args):
        return subprocess.check_output(['k3s','kubectl','-n',ns,*args],text=True)
    deployment=json.loads(kubectl('get','deployment',dep,'-o','json'))
    if deployment['spec'].get('replicas')!=1:raise RuntimeError('Unexpected replica count')
    services=json.loads(kubectl('get','services','-o','json'))['items']
    labels=deployment['spec']['template']['metadata']['labels']
    matches=[s for s in services if s['spec'].get('selector') and all(labels.get(k)==v for k,v in s['spec']['selector'].items())]
    if len(matches)!=1:raise RuntimeError('Ambiguous Service')
    service=matches[0];name=service['metadata']['name']
    backup=root/'original-service.json'
    with backup.open('x') as out:json.dump(service,out)
    selector=','.join(k+'='+v for k,v in deployment['spec']['selector']['matchLabels'].items())
    patch=[{'op':'add','path':'/spec/selector/oa-migration-paused','value':'true'}]
    kubectl('patch','service',name,'--type=json','-p',json.dumps(patch))
    print('NEW_REQUESTS_BLOCKED',flush=True)
    time.sleep(20)
    check="from pathlib import Path; print(sum(1 for p in ['/proc/net/tcp','/proc/net/tcp6'] for l in Path(p).read_text().splitlines()[1:] if l.split()[1].endswith(':1F90') and l.split()[3]=='01'))"
    drained=False
    for _ in range(30):
        pods=json.loads(kubectl('get','pods','-l',selector,'-o','json'))['items']
        if len(pods)!=1:break
        active=int(kubectl('exec',pods[0]['metadata']['name'],'--','python','-c',check).strip())
        if active==0:drained=True;break
        print('WAITING_CONNECTIONS',active,flush=True);time.sleep(10)
    if not drained:
        kubectl('patch','service',name,'--type=json','-p',json.dumps([{'op':'replace','path':'/spec/selector','value':service['spec']['selector']}]))
        raise RuntimeError('Drain failed; old Service restored')
    kubectl('scale','deployment',dep,'--replicas=0')
    for _ in range(60):
        try:final.stopped(ctx);break
        except ValueError:time.sleep(5)
    else:raise RuntimeError('Pod shutdown incomplete; inspect before continuing')
    print('SOURCE_STOPPED',flush=True)
    final.upload('cutover-20261128')

if __name__=='__main__':main()
