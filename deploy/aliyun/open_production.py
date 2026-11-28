"""Verify original admin login, then replace public maintenance with OA routes."""
from pathlib import Path
import subprocess
import json
import time

CONF='''server {
 listen 443 ssl;
 server_name zhongqinoa01.com;
 ssl_certificate /etc/letsencrypt/live/zhongqinoa01.com/fullchain.pem;
 ssl_certificate_key /etc/letsencrypt/live/zhongqinoa01.com/privkey.pem;
 ssl_protocols TLSv1.2 TLSv1.3;
 client_max_body_size 0;
 proxy_read_timeout 600s;
 proxy_send_timeout 600s;
 proxy_http_version 1.1;
 proxy_set_header Host $host;
 proxy_set_header X-Forwarded-Proto https;
 proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
 location = /__migration_health { default_type text/plain; return 200 "OA production ready"; }
 location /api/ {
  proxy_pass http://127.0.0.1:18091;
  proxy_set_header Upgrade $http_upgrade;
  proxy_set_header Connection "upgrade";
  proxy_set_header Host $host;
  proxy_set_header X-Forwarded-Proto https;
  proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
  proxy_request_buffering off;
 }
 location /desktop-updates/ { proxy_pass http://127.0.0.1:18091; }
 location / { proxy_pass http://127.0.0.1:18090; }
}
server {
 listen 80;
 server_name zhongqinoa01.com;
 location /.well-known/acme-challenge/ { root /var/www/letsencrypt; }
 location / { return 301 https://$host$request_uri; }
}
'''

LOGIN='''import json,urllib.request,urllib.error
from app.core.config import settings
base='http://127.0.0.1:8080/api/v1'
data=json.dumps({'username':settings.initial_admin_username,'password':settings.initial_admin_password}).encode()
with urllib.request.urlopen(urllib.request.Request(base+'/auth/login',data=data,headers={'Content-Type':'application/json'}),timeout=20) as r: token=json.load(r)['access_token']
headers={'Authorization':'Bearer '+token}
with urllib.request.urlopen(urllib.request.Request(base+'/auth/me',headers=headers),timeout=20) as r: assert 'ADMIN' in json.load(r)['roles']
with urllib.request.urlopen(urllib.request.Request(base+'/projects',headers=headers),timeout=20) as r: assert r.status==200
try:urllib.request.urlopen(base+'/projects',timeout=20)
except urllib.error.HTTPError as e:assert e.code==401
else:raise AssertionError('Unauthenticated project access')
print('ORIGINAL_LOGIN_AND_PERMISSIONS_VERIFIED')
'''

def main():
    state=Path('/data/oa/migration-oss/pre-activation-cutover-20261128')
    assert (state/'internal-start-verified.json').is_file()
    compose=['docker','compose','-p','oa-production','-f','/opt/oa/deployment/compose.production.json']
    backend=subprocess.check_output(compose+['ps','-q','backend'],text=True).strip()
    assert backend
    subprocess.run(['docker','exec','-i',backend,'/opt/venv/bin/python','-'],input=LOGIN,text=True,check=True)
    path=Path('/etc/nginx/conf.d/oa-migration-public.conf')
    previous=path.read_bytes()
    with (state/'maintenance-nginx.conf').open('xb') as out:out.write(previous)
    path.write_text(CONF)
    try:subprocess.run(['nginx','-t'],check=True)
    except Exception:path.write_bytes(previous);raise
    subprocess.run(['systemctl','reload','nginx'],check=True)
    (state/'public-opened.json').write_text(json.dumps({'time':time.time(),'note':'New production may now receive writes; no blind rollback.'}))
    for route in ['/','/api/v1/health']:
        for attempt in range(10):
            result=subprocess.run(['curl','--fail','--silent','--show-error','--output','/dev/null','--resolve','zhongqinoa01.com:443:127.0.0.1','https://zhongqinoa01.com'+route])
            if result.returncode==0:break
            time.sleep(1)
        else:raise RuntimeError('Public route did not become ready: '+route)
    print('PUBLIC_PRODUCTION_ENABLED',flush=True)

if __name__=='__main__':main()
