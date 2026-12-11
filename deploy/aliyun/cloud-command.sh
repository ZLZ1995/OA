#!/bin/bash
# Registered once as a parameterless, instance-scoped Cloud Assistant command.
set -euo pipefail
umask 077
mountpoint -q /data
exec 9>/opt/oa/deployment/github-release.lock
flock -n 9
tmp=$(mktemp -d)
trap 'rm -rf -- "$tmp"' EXIT
cd "$tmp"
api=https://api.github.com/repos/ZLZ1995/OA
get() { curl -fsSL --retry 3 --max-time 300 "$1"; }
# The workflow concurrency group permits only one running main release.
get "$api/actions/workflows/aliyun-production.yml/runs?branch=main&event=workflow_dispatch&status=in_progress" > runs.json
read -r id attempt sha < <(python3 - <<'PY'
import json, re
runs = json.load(open("runs.json"))["workflow_runs"]
if len(runs) != 1:
    raise SystemExit("Expected exactly one running main release")
run = runs[0]
assert run["head_repository"]["full_name"] == "ZLZ1995/OA"
assert re.fullmatch("[0-9a-f]{40}", run["head_sha"])
print(int(run["id"]), int(run["run_attempt"]), run["head_sha"])
PY
)
# A retry of the deploy job may reuse a package from an earlier attempt.
while (( attempt > 0 )); do
    tag="oa-aliyun-$id-$attempt"
    if get "$api/releases/tags/$tag" > release.json; then break; fi
    (( --attempt > 0 )) || exit 1
done
digest=$(python3 - "$sha" <<'PY'
import json, re, sys
release = json.load(open("release.json"))
assert release["target_commitish"] == sys.argv[1]
assets = [a for a in release["assets"] if a["name"] == "oa.tgz"]
assert len(assets) == 1 and re.fullmatch("sha256:[0-9a-f]{64}", assets[0]["digest"])
print(assets[0]["digest"].split(":")[1])
PY
)
python3 - <<'DOWNLOAD'
import concurrent.futures
import json
from pathlib import Path
import shutil
import subprocess

asset = next(a for a in json.loads(Path("release.json").read_text())["assets"] if a["name"] == "oa.tgz")
asset_url = f"https://api.github.com/repos/ZLZ1995/OA/releases/assets/{int(asset['id'])}"
total = int(asset["size"])
chunk_size = 512 * 1024

def download(start):
    end = min(start + chunk_size, total) - 1
    part = Path(f"part-{start}")
    subprocess.run([
        "curl", "-fsSL", "--retry", "3", "--connect-timeout", "20", "--max-time", "240",
        "--header", "Accept: application/octet-stream", "--range", f"{start}-{end}",
        "--output", str(part), f"{asset_url}?part={start}",
    ], check=True)
    if part.stat().st_size != end - start + 1:
        raise ValueError(f"Unexpected byte count in range {start}-{end}")
    return part

with concurrent.futures.ThreadPoolExecutor(max_workers=6) as pool, open("oa.tgz", "wb") as bundle:
    for part in pool.map(download, range(0, total, chunk_size)):
        with part.open("rb") as stream:
            shutil.copyfileobj(stream, bundle)
        part.unlink()
print(f"Downloaded {total} bytes", flush=True)
DOWNLOAD
echo "$digest  oa.tgz" | sha256sum -c -
tar -xzf oa.tgz
read -r previous < expected-live.txt
[[ "$previous" =~ ^(signoff-0104b36ce3d1|gh-[0-9a-f]{40})$ ]]
python3 deploy/aliyun/release.py "$sha" "$previous"
