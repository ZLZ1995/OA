"""Submit the checked GitHub package to the configured ECS instance."""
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
command_id = checked("COMMAND_ID", r"c-[A-Za-z0-9]+")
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


result = ecs("InvokeCommand", {
    "RegionId": region, "InstanceId.1": instance, "CommandId": command_id,
    "ClientToken": f"oa-{os.environ['GITHUB_RUN_ID']}-{os.environ['GITHUB_RUN_ATTEMPT']}",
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
