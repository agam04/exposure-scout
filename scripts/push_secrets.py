"""Copy secret values from .env to Secret Manager (new version if the secret exists). Prints names only.

Usage: python scripts/push_secrets.py [--project assignment-4-516718] [NAME ...]
Default names: every secret deploy.sh mounts.
"""

from __future__ import annotations

import argparse
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
NAMES = [
    "DATABASE_URL_AGENT_RO",
    "DATABASE_URL_WRITER",
    "DATABASE_URL_LOG",
    "DATABASE_URL_CKPT",
    "NIM_API_KEY",
    "SCOUT_ADMIN_TOKEN",
    "SEC_USER_AGENT",
]


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--project", default="assignment-4-516718")
    ap.add_argument("names", nargs="*")
    a = ap.parse_args()
    env = {}
    for line in (ROOT / ".env").read_text().splitlines():
        if "=" in line and not line.lstrip().startswith("#"):
            k, v = line.split("=", 1)
            env[k.strip()] = v.strip().strip('"')
    for name in a.names or NAMES:
        value = env.get(name, "")
        if not value or "CHANGE_ME" in value or "FILL_ME" in value:
            print(f"skip   {name} (empty in .env)")
            continue
        exists = (
            subprocess.run(
                ["gcloud", "secrets", "describe", name, "--project", a.project], capture_output=True
            ).returncode
            == 0
        )
        cmd = (
            ["gcloud", "secrets", "versions", "add", name]
            if exists
            else ["gcloud", "secrets", "create", name, "--replication-policy", "automatic"]
        )
        r = subprocess.run([*cmd, "--project", a.project, "--data-file=-"], input=value.encode(), capture_output=True)
        print(f"{'ok    ' if r.returncode == 0 else 'FAILED'} {name} ({'new version' if exists else 'created'})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
