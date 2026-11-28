"""Replace the stopped old writer with an HTTPS proxy and restore its Service."""
import json
from pathlib import Path
import subprocess
import sys

def main():
    root=Path('/opt/oa-migration')
    sys.path.insert(0,str(root))
    import oss_final
    ctx=json.loads((root/'context.json').read_text())
    oss_final.stopped(ctx)
    subprocess.run(['curl','--fail','--silent','--show-error','--resolve','zhongqinoa01.com:443:118.178.171.104','https://zhongqinoa01.com/api/v1/health'],check=True)
    def kubectl(*args):return subprocess.check_output(['k3s','kubectl','-n',ctx['namespace'],*args],text=True)
    print(kubectl('apply','-f',str(root/'legacy-bridge-configmap.json')))
    print(kubectl('patch','deployment',ctx['deployment'],'--type=merge','--patch-file',str(root/'legacy-bridge-patch.json')))
    print(kubectl('rollout','status','deployment/'+ctx['deployment'],'--timeout=180s'))
    deployment=json.loads(kubectl('get','deployment',ctx['deployment'],'-o','json'))
    containers=deployment['spec']['template']['spec']['containers']
    assert len(containers)==1 and containers[0]['image']=='docker.io/library/nginx:1.28-alpine'
    assert not containers[0].get('env')
    assert all(v.get('configMap') for v in deployment['spec']['template']['spec']['volumes'])
    service=json.loads((root/'original-service.json').read_text())
    patch=[{'op':'replace','path':'/spec/selector','value':service['spec']['selector']}]
    print(kubectl('patch','service',service['metadata']['name'],'--type=json','-p',json.dumps(patch)))
    print('LEGACY_BRIDGE_ACTIVE_NO_OLD_WRITER',flush=True)

if __name__=='__main__':main()
