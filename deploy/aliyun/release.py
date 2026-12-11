"""Runs only inside the GitHub-triggered production Cloud Assistant job."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import time
from urllib.error import HTTPError
from urllib.request import urlopen

CONFIG = Path("/opt/oa/deployment/compose.production.json")
COMPOSE = ["docker", "compose", "-p", "oa-production", "-f", str(CONFIG)]
SERVICES = ("backend", "frontend")


def run(*args):
    subprocess.run(args, check=True)


def output(*args):
    return subprocess.check_output(args, text=True).strip()


def install_config(source):
    with tempfile.NamedTemporaryFile(dir=CONFIG.parent, delete=False) as tmp:
        temp = Path(tmp.name)
    try:
        shutil.copy2(source, temp)
        os.replace(temp, CONFIG)
    finally:
        temp.unlink(missing_ok=True)


def check_release(sha):
    with urlopen("http://127.0.0.1:18091/api/v1/health", timeout=10) as r:
        if json.load(r)["status"] != "ok":
            raise RuntimeError("Backend health failed")
    try:
        urlopen("http://127.0.0.1:18091/api/v1/report-revisions/0", timeout=10)
    except HTTPError as err:
        if err.code != 401:
            raise
    else:
        raise RuntimeError("Unauthenticated revisions request should require login")
    for resource, expected in [("oa-release.txt", (sha + "\n").encode()), ("index.html", Path("web/index.html").read_bytes())]:
        with urlopen("http://127.0.0.1:18090/" + resource, timeout=10) as r:
            if r.read() != expected:
                raise RuntimeError("Unexpected frontend content: " + resource)


def main(sha, previous):
    os.umask(0o077)
    if Path("web/oa-release.txt").read_text().strip() != sha:
        raise ValueError("Frontend release mismatch")
    config = json.loads(CONFIG.read_text())
    target = "gh-" + sha
    for service in SERVICES:
        name = "oa-" + service
        image = config["services"][service]["image"]
        cid = output(*COMPOSE, "ps", "-q", service)
        if image not in {name + ":" + previous, name + ":" + target} or not cid:
            raise RuntimeError("Unexpected running baseline for " + service)
        if output("docker", "inspect", "-f", "{{.Image}}", cid) != output("docker", "image", "inspect", "-f", "{{.Id}}", image):
            raise RuntimeError("Running image differs from compose: " + service)
    if all(config["services"][s]["image"].endswith(":" + target) for s in SERVICES):
        check_release(sha)
        return
    if any(not config["services"][s]["image"].endswith(":" + previous) for s in SERVICES):
        raise RuntimeError("Mixed baseline")
    # Inherit the production server, ports, nginx rules and Python runtime.
    # Changes to Python dependencies require a separate base image upgrade.
    cid = output(*COMPOSE, "ps", "-q", "backend")
    live_req = output("docker", "exec", cid, "cat", "/app/backend/requirements.txt")
    if live_req != Path("backend/requirements.txt").read_text().strip():
        raise RuntimeError("Runtime dependencies differ")
    for service, directory, instructions in [
        ("backend", "backend", "COPY app/ /app/backend/app/\nCOPY migrations/ /app/backend/migrations/"),
        ("frontend", "web", "COPY . /usr/share/nginx/html/"),
    ]:
        dockerfile = Path(service + ".Dockerfile")
        dockerfile.write_text(f"FROM oa-{service}:{previous}\n{instructions}\n")
        # tar is extracted under a private directory; nginx workers need readable assets.
        run("chmod", "-R", "a+rX", directory)
        run("docker", "build", "--network=none", "-f", str(dockerfile), "-t", f"oa-{service}:{target}", directory)
        config["services"][service]["image"] = f"oa-{service}:{target}"
    run("docker", "run", "--rm", "--network=none", "-w", "/app/backend", "--entrypoint", "python",
        "oa-backend:" + target, "-c", "from app.api.router import api_router; p={r.path for r in api_router.routes}; assert any('/report-revisions/' in s for s in p) and any(s.endswith('/return-owner-upload') for s in p)")
    for service, filename, expected in json.loads(Path("inherited-media.json").read_text()):
        actual = output("docker", "run", "--rm", "--network=none", "--entrypoint", "sha256sum",
                        f"oa-{service}:{target}", filename).split()[0]
        if actual != expected:
            raise RuntimeError(f"Candidate image differs from GitHub for {filename}")
    previous_config = CONFIG.with_name(f"compose.before-{sha[:12]}-{time.time_ns()}.json")
    shutil.copy2(CONFIG, previous_config)
    candidate = previous_config.with_suffix(".candidate.json")
    shutil.copy2(CONFIG, candidate)
    candidate.write_text(json.dumps(config, indent=2))
    run("docker", "compose", "-p", "oa-production", "-f", str(candidate), "config", "--quiet")
    # Existing production backup verifies SQLite restore and attachment readback.
    run("python3", "/usr/local/sbin/oa-production-backup.py")
    activate = [*COMPOSE, "up", "-d", "--no-deps", "--wait", "--wait-timeout", "180", *SERVICES]
    install_config(candidate)
    try:
        run(*activate)
        check_release(sha)
    except BaseException:
        install_config(previous_config)
        run(*activate)
        raise
    print("Verified OA release", sha, flush=True)


if __name__ == "__main__":
    main(*sys.argv[1:])
