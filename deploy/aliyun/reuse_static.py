"""Omit unchanged training media from the transport package, verifying both baselines."""
import hashlib
import json
from pathlib import Path
import re
import subprocess
import sys

bundle = Path(sys.argv[1])
previous = sys.argv[2]
if previous == "signoff-0104b36ce3d1":
    previous_sha = "0104b36ce3d1e542749d790437e8c8c92ad30952"
elif re.fullmatch(r"gh-[0-9a-f]{40}", previous):
    previous_sha = previous[3:]
else:
    raise ValueError("Unknown baseline tag")

manifest = []
for directory, pattern, repo_prefix, service, image_prefix in [
    ("backend/app/data/help-assets", "*.png", "backend/app/data/help-assets", "backend", "/app/backend/app/data/help-assets"),
    ("web", "*.docx", "frontend/public", "frontend", "/usr/share/nginx/html"),
]:
    for asset in (bundle / directory).glob(pattern):
        blob = subprocess.run(["git", "rev-parse", "--verify", f"{previous_sha}:{repo_prefix}/{asset.name}"],
                              capture_output=True, text=True)
        digest = subprocess.check_output(["git", "hash-object", str(asset)], text=True).strip()
        if blob.returncode == 0 and blob.stdout.strip() == digest:
            manifest.append([service, f"{image_prefix}/{asset.name}", hashlib.sha256(asset.read_bytes()).hexdigest()])
            asset.unlink()
(bundle / "inherited-media.json").write_text(json.dumps(manifest))
