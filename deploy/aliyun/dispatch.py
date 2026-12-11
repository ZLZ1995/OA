"""Submit the checked GitHub package to the configured ECS instance."""
import base64
import json
import os
import re
import time

from aliyunsdkcore.auth.credentials import StsTokenCredential
from aliyunsdkcore.client import AcsClient
from aliyunsdkcore.request import CommonRequest


def checked(name, pattern):
    value = os.environ[name]
    if not re.fullmatch(pattern, value):
        raise ValueError(f"Invalid {name}")
    return value


region = "cn-hangzhou"
sha = checked("GITHUB_SHA", r"[0-9a-f]{40}")
digest = checked("PACKAGE_SHA256", r"[0-9a-f]{64}")
tag = checked("ASSET_TAG", r"oa-aliyun-[0-9]+-[0-9]+")
previous = checked("EXPECTED_LIVE", r"(?:signoff-0104b36ce3d1|gh-[0-9a-f]{40})")
instance = checked("ECS_ID", r"i-[A-Za-z0-9]+")
credential = StsTokenCredential(os.environ["CLOUD_ID"], os.environ["CLOUD_KEY"], os.environ["CLOUD_TOKEN"])
client = AcsClient(region_id=region, credential=credential, auto_retry=False)


def ecs(action, params):
    request = CommonRequest()
    request.set_accept_format("json")
    request.set_method("POST")
    request.set_protocol_type("https")
    request.set_domain(f"ecs.{region}.aliyuncs.com")
    request.set_version("2014-05-26")
    request.set_action_name(action)
    for name, value in params.items():
        request.add_query_param(name, value)
    return json.loads(client.do_action_with_exception(request))


command = f"""#!/bin/bash
set -euo pipefail
umask 077
mountpoint -q /data
exec 9>/opt/oa/deployment/github-release.lock
flock -n 9
tmp=$(mktemp -d)
trap 'rm -rf -- "$tmp"' EXIT
cd "$tmp"
curl -fLsS --retry 3 --max-time 300 -o oa.tgz 'https://github.com/ZLZ1995/OA/releases/download/{tag}/oa.tgz'
echo '{digest}  oa.tgz' | sha256sum -c -
tar -xzf oa.tgz
python3 deploy/aliyun/release.py {sha} {previous}
"""
result = ecs("RunCommand", {
    "RegionId": region, "InstanceId.1": instance, "Type": "RunShellScript",
    "Name": f"OA-GitHub-{sha[:12]}", "Timeout": "3000",
    "CommandContent": base64.b64encode(command.encode()).decode(),
    "ClientToken": f"{tag}-{os.environ['GITHUB_RUN_ATTEMPT']}",
})
invocation = result["InvokeId"]
print(f"Cloud Assistant invocation {invocation}", flush=True)
for _ in range(220):
    time.sleep(15)
    response = ecs("DescribeInvocationResults", {"RegionId": region, "InvokeId": invocation, "InstanceId": instance})
    rows = response["Invocation"]["InvocationResults"]["InvocationResult"]
    if not rows or rows[0]["InvocationStatus"] in {"Pending", "Scheduled", "Running", "Stopping"}:
        continue
    row = rows[0]
    print(f"Invocation {row['InvocationStatus']}; exit code {row.get('ExitCode')}", flush=True)
    if row["InvocationStatus"] != "Success" or str(row.get("ExitCode")) != "0":
        raise SystemExit("See Cloud Assistant execution output in the production account.")
    break
else:
    raise SystemExit("Invocation has not finished. Check its ID before retrying.")
