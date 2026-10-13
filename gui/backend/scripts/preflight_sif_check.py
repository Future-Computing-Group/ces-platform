#!/usr/bin/env python3
"""
Verify a remote CES SIF entrypoint and, optionally, its SHA-256.

Usage:
    python3 gui/backend/scripts/preflight_sif_check.py --ssh-host cluster --sif-path /path/ces.sif
"""

from __future__ import annotations

import argparse
import re
import shlex
import subprocess
import sys

DEFAULT_SSH_HOST = ""
DEFAULT_SIF_PATH = ""


def _ssh_run(host: str, cmd: str, timeout: int = 30) -> tuple[int, str, str]:
    """Run a command on a remote host via SSH. Returns (returncode, stdout, stderr)."""
    proc = subprocess.run(
        ["ssh", "-o", "ConnectTimeout=10", "-o", "BatchMode=yes", host, cmd],
        capture_output=True,
        text=True,
        timeout=timeout,
    )
    return proc.returncode, proc.stdout.strip(), proc.stderr.strip()


def check_sif_exists(host: str, sif_path: str) -> bool:
    rc, out, _ = _ssh_run(host, f"test -f {shlex.quote(sif_path)} && echo EXISTS || echo MISSING")
    return "EXISTS" in out


def _runtime_prefix(sif_path: str) -> str:
    quoted = shlex.quote(sif_path)
    return (
        'RUNTIME=""; for c in apptainer appcontainer singularity; do '
        'command -v "$c" >/dev/null 2>&1 && RUNTIME="$c" && break; done; '
        '[ -n "$RUNTIME" ] || exit 127; '
        f'"$RUNTIME" exec {quoted} '
    )


def extract_entrypoint_version(host: str, sif_path: str) -> str | None:
    """Extract ENTRYPOINT_VERSION from the entrypoint.py inside the SIF."""
    rc, out, err = _ssh_run(
        host,
        _runtime_prefix(sif_path)
        + "grep -oP 'ENTRYPOINT_VERSION\\s*=\\s*\"\\K[^\"]+' /app/entrypoint.py 2>/dev/null",
        timeout=60,
    )
    if rc == 0 and out:
        return out.splitlines()[0].strip()
    return None


def check_multi_round_support(host: str, sif_path: str) -> bool:
    """Check if the entrypoint contains multi-round training code."""
    rc, out, _ = _ssh_run(
        host,
        _runtime_prefix(sif_path) + "grep -c 'train_round_' /app/entrypoint.py 2>/dev/null",
        timeout=60,
    )
    try:
        return int(out.splitlines()[0].strip()) > 0
    except (ValueError, IndexError):
        return False


def main() -> int:
    p = argparse.ArgumentParser(description="Pre-flight SIF verification for CES experiments")
    p.add_argument("--ssh-host", default=DEFAULT_SSH_HOST, help=f"SSH host (default: {DEFAULT_SSH_HOST})")
    p.add_argument("--sif-path", default=DEFAULT_SIF_PATH, help="Path to SIF on remote host")
    p.add_argument("--expected-version", default=None, help="Expected ENTRYPOINT_VERSION string")
    p.add_argument("--expected-sha256", default=None, help="Expected complete SIF SHA-256")
    args = p.parse_args()

    print(f"Pre-flight SIF check: {args.ssh_host}:{args.sif_path}")
    print("=" * 60)

    expected_sha256 = str(args.expected_sha256 or "").removeprefix("sha256:").lower()
    if expected_sha256 and not re.fullmatch(r"[0-9a-f]{64}", expected_sha256):
        print("Pre-flight FAILED: --expected-sha256 must be a complete SHA-256 digest.")
        return 2

    if not args.ssh_host or not args.sif_path:
        print("Pre-flight FAILED: --ssh-host and --sif-path are required.")
        return 2

    all_pass = True

    # Check 1: SIF exists
    print(f"[1/3] Checking SIF exists...", end=" ")
    try:
        exists = check_sif_exists(args.ssh_host, args.sif_path)
    except Exception as e:
        print(f"ERROR: {e}")
        print("\nPre-flight FAILED: cannot reach remote host or SSH error.")
        return 1
    if exists:
        print("PASS")
    else:
        print("FAIL - SIF not found")
        print(f"\nPre-flight FAILED: SIF does not exist at {args.sif_path}")
        print("Rebuild and deploy with:")
        print(f"  docker build -f Dockerfile.simulation -t ces-sim:latest .")
        print(f"  # Then convert to SIF and scp to {args.sif_path}")
        return 1

    if expected_sha256:
        print("[2/4] Verifying SIF SHA-256...", end=" ")
        rc, out, _ = _ssh_run(
            args.ssh_host,
            f"sha256sum {shlex.quote(args.sif_path)} | awk '{{print $1}}'",
            timeout=600,
        )
        actual = out.splitlines()[0].strip().lower() if rc == 0 and out else ""
        if actual != expected_sha256:
            print(f"FAIL - expected {expected_sha256}, got {actual or 'unavailable'}")
            return 1
        print("PASS")

    # Check 2: Entrypoint version
    print(f"[{'3/4' if expected_sha256 else '2/3'}] Extracting entrypoint version...", end=" ")
    version = extract_entrypoint_version(args.ssh_host, args.sif_path)
    if version:
        print(f"FOUND: {version}")
        if args.expected_version and version != args.expected_version:
            print(f"       WARNING: expected '{args.expected_version}', got '{version}'")
            all_pass = False
    else:
        print("FAIL - no ENTRYPOINT_VERSION found (old entrypoint)")
        all_pass = False

    # Check 3: Multi-round training support
    print(f"[{'4/4' if expected_sha256 else '3/3'}] Checking multi-round training support...", end=" ")
    has_multi_round = check_multi_round_support(args.ssh_host, args.sif_path)
    if has_multi_round:
        print("PASS")
    else:
        print("FAIL - no train_round_ code found (old entrypoint)")
        all_pass = False

    print("=" * 60)
    if all_pass:
        print("Pre-flight PASSED: SIF is ready for multi-round experiments.")
        return 0
    else:
        print("Pre-flight FAILED: SIF needs to be rebuilt with the latest entrypoint.")
        print("\nTo fix:")
        print("  1. docker build -f Dockerfile.simulation -t ces-sim:latest .")
        print("  2. Publish the image and let CES materialize it on Roihu, or pre-stage a SIF")
        print(f"  3. Re-run this check: python3 {__file__} --ssh-host {args.ssh_host}")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
