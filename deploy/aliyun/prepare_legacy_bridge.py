"""Generate source-host rollback evidence and a proxy patch; do not apply it."""
import json
import os
from pathlib import Path
import subprocess


def build_patch(deployment):
    containers=deployment['spec']['template']['spec']['containers']
    if len(containers)!=1 or deployment['metadata']['name']!='service-69e06fdf345a78e2a2f77517':
        raise ValueError('Unexpected source workload')
    container={
        'name':containers[0]['name'],
        'image':'docker.io/library/nginx:1.28-alpine',
        'imagePullPolicy':'IfNotPresent',
        'ports':[{'containerPort':8080,'name':'http'}],
        'volumeMounts':[
            {'name':'legacy-bridge-config','mountPath':'/etc/nginx/nginx.conf','subPath':'nginx.conf','readOnly':True},
            {'name':'legacy-bridge-config','mountPath':'/etc/nginx/oa-ca.crt','subPath':'ca-bundle.crt','readOnly':True},
        ],
        'resources':containers[0].get('resources',{}),
        'readinessProbe':{'httpGet':{'path':'/','port':8080},'initialDelaySeconds':3,'periodSeconds':10},
    }
    return {'spec':{'replicas':1,'template':{'spec':{
        'containers':[container], 'initContainers':None,
        'volumes':[{'name':'legacy-bridge-config','configMap':{'name':'oa-legacy-bridge'}}],
    }}}}


if __name__=='__main__':
    os.umask(0o077)
    root=Path('/opt/oa-migration')
    context=json.loads((root/'context.json').read_text())
    raw=subprocess.check_output(['k3s','kubectl','get','deployment',context['deployment'],'-n',context['namespace'],'-o','json'])
    original=root/'original-deployment.json'
    if original.exists(): raise ValueError('Original deployment backup already exists; do not overwrite')
    original.write_bytes(raw)
    deployment=json.loads(raw)
    patch=build_patch(deployment)
    (root/'legacy-bridge-patch.json').write_text(json.dumps(patch))
    config={'apiVersion':'v1','kind':'ConfigMap','metadata':{'name':'oa-legacy-bridge','namespace':context['namespace']},'data':{'nginx.conf':(root/'legacy-bridge.conf').read_text(),'ca-bundle.crt':Path('/etc/ssl/certs/ca-certificates.crt').read_text()}}
    (root/'legacy-bridge-configmap.json').write_text(json.dumps(config))
    print('LEGACY_BRIDGE_PREPARED_NOT_APPLIED')
