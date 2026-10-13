#!/usr/bin/env python3
"""Local development CLI for CES.

This script is the implementation behind `make start` and `./start_gui.sh`.
It keeps process orchestration, Docker checks, and local convenience flags in
one testable Python entry point instead of growing a large shell script.
"""

from __future__ import annotations

import argparse
import json
import os
import shlex
import shutil
import signal
import socket
import ssl
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterable, Optional
from urllib.parse import unquote, urlparse


ROOT = Path(__file__).resolve().parents[1]
BACKEND_DIR = ROOT / "gui" / "backend"
FRONTEND_DIR = ROOT / "gui" / "frontend"
RUNTIME_DIR = ROOT / ".ces" / "runtime"
REMOTE_TARGETS_FILE = RUNTIME_DIR / "remote_targets_ready.json"


def get_default_image_from_config() -> str:
    config_path = ROOT / "config.json"
    if config_path.exists():
        try:
            with open(config_path, "r") as f:
                return json.load(f).get("default_docker_image") or "ces-sim:latest"
        except Exception:
            pass
    return "ces-sim:latest"


def run(
    args: list[str],
    *,
    cwd: Path = ROOT,
    env: Optional[dict[str, str]] = None,
    check: bool = False,
    capture: bool = False,
) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        args,
        cwd=str(cwd),
        env=env,
        check=check,
        text=True,
        stdout=subprocess.PIPE if capture else None,
        stderr=subprocess.STDOUT if capture else None,
    )


def command_exists(name: str) -> bool:
    return shutil.which(name) is not None


def port_open(host: str, port: int, timeout: float = 0.4) -> bool:
    try:
        with socket.create_connection((host, port), timeout=timeout):
            return True
    except OSError:
        return False


def _redis_command(*parts: str) -> bytes:
    encoded = [part.encode("utf-8") for part in parts]
    chunks = [f"*{len(encoded)}\r\n".encode("ascii")]
    for part in encoded:
        chunks.extend((f"${len(part)}\r\n".encode("ascii"), part, b"\r\n"))
    return b"".join(chunks)


def redis_ping(redis_url: str, timeout: float = 0.8) -> tuple[bool, str]:
    """Verify a Redis endpoint with AUTH/SELECT/PING without extra dependencies."""
    parsed = urlparse(redis_url)
    if parsed.scheme not in {"redis", "rediss"}:
        return False, f"unsupported URL scheme {parsed.scheme!r}"

    host = parsed.hostname or "127.0.0.1"
    port = parsed.port or 6379
    try:
        database = int((parsed.path or "/0").lstrip("/") or "0")
    except ValueError:
        return False, "invalid Redis database number"

    commands: list[bytes] = []
    if parsed.password is not None:
        password = unquote(parsed.password)
        username = unquote(parsed.username) if parsed.username else ""
        commands.append(_redis_command("AUTH", username, password) if username else _redis_command("AUTH", password))
    if database:
        commands.append(_redis_command("SELECT", str(database)))
    commands.append(_redis_command("PING"))

    try:
        connection = socket.create_connection((host, port), timeout=timeout)
        if parsed.scheme == "rediss":
            connection = ssl.create_default_context().wrap_socket(connection, server_hostname=host)
        with connection:
            connection.settimeout(timeout)
            response = b""
            for command in commands:
                connection.sendall(command)
                response = connection.recv(4096)
                if not response:
                    return False, "connection closed without a response"
                if response.startswith(b"-"):
                    message = response[1:].split(b"\r\n", 1)[0].decode("utf-8", errors="replace")
                    return False, message
            if response.startswith(b"+PONG"):
                return True, "PONG"
            return False, "unexpected Redis response"
    except OSError as exc:
        return False, str(exc)


def _redis_endpoint_label(redis_url: str) -> str:
    parsed = urlparse(redis_url)
    database = (parsed.path or "/0").lstrip("/")
    return f"{parsed.hostname or '127.0.0.1'}:{parsed.port or 6379}/{database}"


def _available_loopback_port(start: int = 6380, stop: int = 6399) -> int:
    for port in range(start, stop + 1):
        if not port_open("127.0.0.1", port):
            return port
    raise RuntimeError(f"No free loopback Redis port in {start}-{stop}")


def _existing_compose_redis_url(env: dict[str, str]) -> Optional[str]:
    if not command_exists("docker"):
        return None
    result = run(["docker", "compose", "port", "redis", "6379"], env=env, capture=True)
    if result.returncode != 0 or not result.stdout:
        return None
    endpoint = result.stdout.strip().splitlines()[-1]
    try:
        host, raw_port = endpoint.rsplit(":", 1)
        port = int(raw_port)
    except (ValueError, TypeError):
        return None
    if host not in {"127.0.0.1", "0.0.0.0", "::", "[::]"}:
        return None
    return f"redis://127.0.0.1:{port}/0"


def print_check(label: str, ok: bool, detail: str = "") -> None:
    status = "OK" if ok else "MISSING"
    suffix = f" - {detail}" if detail else ""
    print(f"{label:24} {status}{suffix}")


def docker_image_present(image: str) -> bool:
    if not command_exists("docker"):
        return False
    result = run(["docker", "image", "inspect", image], capture=True)
    return result.returncode == 0


def docker_available() -> bool:
    return command_exists("docker") and run(["docker", "info"], capture=True).returncode == 0


def cuda_available() -> bool:
    forced = os.getenv("CES_FORCE_CUDA", "").strip().lower()
    if forced in {"1", "true", "yes", "on"}:
        return True
    if forced in {"0", "false", "no", "off"}:
        return False
    if command_exists("nvidia-smi"):
        result = run(["nvidia-smi", "-L"], capture=True)
        if result.returncode == 0 and "GPU" in (result.stdout or ""):
            return True
    if Path("/proc/driver/nvidia/version").exists():
        return True
    visible = os.getenv("CUDA_VISIBLE_DEVICES", "").strip()
    return bool(visible and visible not in {"-1", "none", "None", "void"})


def resolve_maven_profile(requested: str = "auto") -> str:
    profile = (requested or os.getenv("CES_MAVEN_PROFILE") or os.getenv("CES_ND4J_PROFILE") or "auto").strip().lower()
    if profile in {"gpu", "cuda", "nd4j-cuda"}:
        return "cuda"
    if profile in {"cpu", "native", "nd4j-native"}:
        return "native"
    if profile != "auto":
        raise ValueError(f"Unsupported Maven profile '{requested}'. Use auto, native, or cuda.")
    return "cuda" if cuda_available() else "native"


def git_revision() -> str:
    result = run(["git", "rev-parse", "--short=12", "HEAD"], capture=True)
    return result.stdout.strip() if result.returncode == 0 and result.stdout else "unknown"


def ces_version() -> str:
    return os.getenv("CES_VERSION", "0.1.0-dev")


def immutable_image_tag(image: str, version: str, revision: str) -> str:
    if ":" in image.rsplit("/", 1)[-1]:
        base = image.rsplit(":", 1)[0]
    else:
        base = image
    clean_version = version.replace("/", "-").replace(":", "-")
    return f"{base}:{clean_version}-{revision}"


def docker_image_id(image: str) -> str:
    result = run(["docker", "image", "inspect", image, "--format", "{{.Id}}"], capture=True)
    return result.stdout.strip() if result.returncode == 0 and result.stdout else ""


def docker_repo_digest(image: str) -> str:
    result = run(["docker", "image", "inspect", image, "--format", "{{index .RepoDigests 0}}"], capture=True)
    return result.stdout.strip() if result.returncode == 0 and result.stdout else ""


def ssh_base(args: argparse.Namespace) -> list[str]:
    opts = [
        "ssh",
        "-o",
        "BatchMode=yes",
        "-o",
        "ConnectTimeout=20",
        "-o",
        "ConnectionAttempts=3",
        "-o",
        "StrictHostKeyChecking=accept-new",
    ]
    if args.use_ssh_config:
        return [*opts, args.target]
    target = f"{args.user}@{args.target}" if args.user else args.target
    if args.ssh_key:
        opts.extend(["-i", os.path.expanduser(args.ssh_key)])
    if args.bastion:
        jump = args.bastion
        if args.bastion_user:
            jump = f"{args.bastion_user}@{jump}"
        if args.bastion_port:
            jump = f"{jump}:{args.bastion_port}"
        opts.extend(["-J", jump])
    return [*opts, target]


def remote_docker(args: argparse.Namespace) -> str:
    return "sudo -n docker" if args.sudo else "docker"


def remote_shell(args: argparse.Namespace, command: str, *, capture: bool = False) -> subprocess.CompletedProcess[str]:
    return run([*ssh_base(args), command], capture=capture)


def remote_cuda_available(args: argparse.Namespace) -> Optional[bool]:
    probe = (
        "if command -v nvidia-smi >/dev/null 2>&1 && nvidia-smi -L 2>/dev/null | grep -q GPU; then "
        "echo CUDA; "
        "elif [ -f /proc/driver/nvidia/version ]; then "
        "echo CUDA; "
        "else echo NO_CUDA; fi"
    )
    result = remote_shell(args, probe, capture=True)
    if result.returncode != 0:
        return None
    output = (result.stdout or "").strip()
    if "CUDA" in output and "NO_CUDA" not in output:
        return True
    if "NO_CUDA" in output:
        return False
    return None


def load_remote_targets() -> list[dict[str, object]]:
    if not REMOTE_TARGETS_FILE.exists():
        return []
    try:
        data = json.loads(REMOTE_TARGETS_FILE.read_text(encoding="utf-8"))
        return data if isinstance(data, list) else []
    except Exception:
        return []


def save_remote_target(record: dict[str, object]) -> None:
    RUNTIME_DIR.mkdir(parents=True, exist_ok=True)
    records = load_remote_targets()
    key = (record.get("target"), record.get("runtime"), record.get("image"), record.get("sif_path"))
    records = [
        item for item in records
        if (item.get("target"), item.get("runtime"), item.get("image"), item.get("sif_path")) != key
    ]
    records.append(record)
    REMOTE_TARGETS_FILE.write_text(json.dumps(records, indent=2, sort_keys=True) + "\n", encoding="utf-8")


def build_image(args: argparse.Namespace) -> int:
    image = args.image
    extra_tag = args.extra_tag
    revision = getattr(args, "revision", None) or git_revision()
    version = getattr(args, "version", None) or ces_version()
    maven_profile = resolve_maven_profile(getattr(args, "maven_profile", "auto"))
    cmd = [
        "docker",
        "build",
        "-t",
        image,
        "-t",
        extra_tag,
        "--label",
        f"org.opencontainers.image.title=CES simulator",
        "--label",
        f"org.opencontainers.image.version={version}",
        "--label",
        f"org.opencontainers.image.revision={revision}",
        "--label",
        f"org.ces.maven.profile={maven_profile}",
        "--build-arg",
        f"CES_MAVEN_PROFILE={maven_profile}",
        "-f",
        "Dockerfile.simulation",
        ".",
    ]
    print(f"Building CES simulator image: {image} and {extra_tag}")
    print(f"Selected Maven/ND4J profile: {maven_profile}")
    return run(cmd).returncode


def build_java(args: argparse.Namespace) -> int:
    maven_profile = resolve_maven_profile(getattr(args, "maven_profile", "auto"))
    cmd = ["mvn", f"-P{maven_profile}", "clean", "package", "-Dassembly.skipAssembly=true", "-B", "-ntp"]
    if getattr(args, "skip_tests", False):
        cmd.append("-DskipTests")
    print(f"Building Java simulator with Maven profile: {maven_profile}")
    return run(cmd, cwd=ROOT / "ces").returncode


def tag_image(args: argparse.Namespace) -> int:
    source = args.image
    version = args.version or ces_version()
    revision = args.revision or git_revision()
    target = args.tag or immutable_image_tag(source, version, revision)
    if not docker_image_present(source):
        print(f"Local image {source} is missing. Run `make build-sim` first or pass --build.")
        return 1
    print(f"Tagging {source} as {target}")
    rc = run(["docker", "tag", source, target]).returncode
    if rc == 0:
        print(target)
    return rc


def push_image(args: argparse.Namespace) -> int:
    image = args.tag or args.image
    print(f"Pushing CES simulator image: {image}")
    return run(["docker", "push", image]).returncode


def transfer_docker_image(args: argparse.Namespace, image: str) -> int:
    docker_cmd = remote_docker(args)
    verify = remote_shell(args, f"{docker_cmd} --version >/dev/null && echo OK", capture=True)
    if verify.returncode != 0:
        print("Remote Docker check failed. Ensure Docker exists and sudo is passwordless if --sudo is used.")
        print((verify.stdout or "").strip())
        return verify.returncode

    print(f"Transferring {image} to {args.target} with docker save/load...")
    save_proc = subprocess.Popen(["docker", "save", image], cwd=str(ROOT), stdout=subprocess.PIPE)
    load_proc = subprocess.Popen(
        [*ssh_base(args), f"{docker_cmd} load"],
        cwd=str(ROOT),
        stdin=save_proc.stdout,
        text=False,
    )
    if save_proc.stdout:
        save_proc.stdout.close()
    load_rc = load_proc.wait()
    save_rc = save_proc.wait()
    return load_rc or save_rc


def verify_remote_docker(args: argparse.Namespace, image: str) -> tuple[bool, str]:
    docker_cmd = remote_docker(args)
    image_q = shlex.quote(image)
    probe = (
        f"{docker_cmd} image inspect {image_q} --format '{{{{.Id}}}}' && "
        f"{docker_cmd} run --rm --entrypoint /bin/sh {image_q} "
        f"-lc 'test -f /app/entrypoint.py && test -f /app/ces.jar && echo CES_IMAGE_OK'"
    )
    result = remote_shell(args, probe, capture=True)
    output = (result.stdout or "").strip()
    return result.returncode == 0 and "CES_IMAGE_OK" in output, output


def verify_remote_apptainer(args: argparse.Namespace, sif_path: str) -> tuple[bool, str]:
    runtime = args.apptainer_executable or "apptainer"
    sif_q = shlex.quote(sif_path)
    probe = (
        f"RUNTIME='{runtime}'; "
        f"if ! command -v \"$RUNTIME\" >/dev/null 2>&1; then "
        f"for c in apptainer singularity appcontainer; do command -v \"$c\" >/dev/null 2>&1 && RUNTIME=\"$c\" && break; done; "
        f"fi; "
        f"test -f {sif_q} && \"$RUNTIME\" exec {sif_q} "
        f"/bin/sh -lc 'test -f /app/entrypoint.py && test -f /app/ces.jar && echo CES_SIF_OK'"
    )
    result = remote_shell(args, probe, capture=True)
    output = (result.stdout or "").strip()
    return result.returncode == 0 and "CES_SIF_OK" in output, output


def prepare_remote(args: argparse.Namespace) -> int:
    if not args.target:
        print("--target is required")
        return 2
    if not docker_available() and args.build:
        print("Local Docker daemon is unavailable; cannot build image.")
        return 1

    version = args.version or ces_version()
    revision = args.revision or git_revision()
    immutable_tag = args.tag or immutable_image_tag(args.image, version, revision)
    requested_profile = getattr(args, "maven_profile", "auto")
    if requested_profile == "auto":
        remote_cuda = remote_cuda_available(args)
        if remote_cuda is True:
            selected_maven_profile = "cuda"
        elif remote_cuda is False:
            selected_maven_profile = "native"
        else:
            selected_maven_profile = resolve_maven_profile("auto")
    else:
        selected_maven_profile = resolve_maven_profile(requested_profile)

    if args.build:
        build_args = argparse.Namespace(
            image=args.image,
            extra_tag=args.extra_tag,
            version=version,
            revision=revision,
            maven_profile=selected_maven_profile,
        )
        rc = build_image(build_args)
        if rc != 0:
            return rc

    if args.runtime == "docker":
        if not docker_image_present(args.image):
            print(f"Local image {args.image} is missing.")
            return 1
        rc = run(["docker", "tag", args.image, immutable_tag]).returncode
        if rc != 0:
            return rc

        transport = args.transport
        if transport == "auto":
            transport = "registry" if args.push else "ssh"
        if transport == "registry":
            rc = push_image(argparse.Namespace(image=args.image, tag=immutable_tag))
            if rc != 0:
                return rc
            pull_rc = remote_shell(args, f"{remote_docker(args)} pull {shlex.quote(immutable_tag)}").returncode
            if pull_rc != 0:
                return pull_rc
        elif transport == "ssh":
            rc = transfer_docker_image(args, immutable_tag)
            if rc != 0:
                return rc
        elif transport != "none":
            print(f"Unsupported Docker transport: {transport}")
            return 2

        ok, output = verify_remote_docker(args, immutable_tag)
        ready_image = immutable_tag
        sif_path = ""
    else:
        if not args.sif_path:
            print("--sif-path is required for Apptainer readiness.")
            return 2
        transport = args.transport
        if transport == "auto":
            transport = "registry" if args.push or args.container_source else "sif"
        if transport == "registry":
            if not args.container_source:
                rc = run(["docker", "tag", args.image, immutable_tag]).returncode
                if rc != 0:
                    return rc
                if args.push:
                    rc = push_image(argparse.Namespace(image=args.image, tag=immutable_tag))
                    if rc != 0:
                        return rc
                image_source = f"docker://{immutable_tag}"
            else:
                image_source = args.container_source
            pull_cmd = (
                f"mkdir -p {shlex.quote(str(Path(args.sif_path).parent))} && "
                f"RUNTIME='{args.apptainer_executable or 'apptainer'}'; "
                f"if ! command -v \"$RUNTIME\" >/dev/null 2>&1; then "
                f"for c in apptainer singularity appcontainer; do command -v \"$c\" >/dev/null 2>&1 && RUNTIME=\"$c\" && break; done; fi; "
                f"\"$RUNTIME\" pull {shlex.quote(args.sif_path)} {shlex.quote(image_source)}"
            )
            rc = remote_shell(args, pull_cmd).returncode
            if rc != 0:
                return rc
        elif transport == "sif":
            if not args.local_sif:
                print("--local-sif is required when --runtime apptainer --transport sif.")
                return 2
            remote_dir = str(Path(args.sif_path).parent)
            mkdir_rc = remote_shell(args, f"mkdir -p {shlex.quote(remote_dir)}").returncode
            if mkdir_rc != 0:
                return mkdir_rc
            rsync_ssh = " ".join(shlex.quote(part) for part in ssh_base(args)[:-1])
            rsync_cmd = ["rsync", "-avz", "-e", rsync_ssh, args.local_sif, f"{ssh_base(args)[-1]}:{args.sif_path}"]
            rc = run(rsync_cmd).returncode
            if rc != 0:
                return rc
        elif transport != "none":
            print(f"Unsupported Apptainer transport: {transport}")
            return 2

        ok, output = verify_remote_apptainer(args, args.sif_path)
        ready_image = args.container_source or immutable_tag
        sif_path = args.sif_path

    if not ok:
        print("Remote verification failed:")
        print(output)
        return 1

    record = {
        "status": "ready",
        "prepared_at": datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z"),
        "target": args.target,
        "runtime": args.runtime,
        "transport": transport,
        "remote_dir": args.remote_dir or "",
        "image": ready_image,
        "sif_path": sif_path,
        "version": version,
        "revision": revision,
        "maven_profile": selected_maven_profile,
        "local_image_id": docker_image_id(args.image) if docker_available() else "",
        "local_repo_digest": docker_repo_digest(immutable_tag) if docker_available() else "",
        "verification_output": output,
    }
    save_remote_target(record)
    print("Remote target marked ready:")
    print(json.dumps(record, indent=2, sort_keys=True))
    return 0


def check(args: argparse.Namespace) -> int:
    print("CES local environment check")
    print("=" * 32)
    print_check("Python", True, sys.version.split()[0])
    for name in ["java", "mvn", "node", "npm", "docker"]:
        exists = command_exists(name)
        detail = shutil.which(name) or ""
        print_check(name, exists, detail)

    check_env = os.environ.copy()
    redis_url = check_env.get("CES_REDIS_URL") or check_env.get("EISIM_REDIS_URL") or "redis://127.0.0.1:6379/0"
    redis_healthy, redis_detail = redis_ping(redis_url)
    if not redis_healthy and "CES_REDIS_URL" not in check_env and "EISIM_REDIS_URL" not in check_env:
        compose_url = _existing_compose_redis_url(check_env)
        if compose_url:
            redis_url = compose_url
            redis_healthy, redis_detail = redis_ping(redis_url)
    print_check(
        "Redis",
        redis_healthy,
        f"{_redis_endpoint_label(redis_url)} {redis_detail}",
    )
    print_check("Backend port 8000", port_open("127.0.0.1", 8000), "listening" if port_open("127.0.0.1", 8000) else "not listening")
    print_check("Frontend port 5173", port_open("127.0.0.1", 5173), "listening" if port_open("127.0.0.1", 5173) else "not listening")

    image = args.image
    try:
        profile = resolve_maven_profile(getattr(args, "maven_profile", "auto"))
    except ValueError as exc:
        profile = f"error: {exc}"
    cuda_detected = cuda_available()
    print_check("CUDA hardware", cuda_detected, "detected" if cuda_detected else "not detected")
    print_check("Maven profile", True, str(profile))
    print_check("Docker daemon", docker_available())
    print_check(f"Image {image}", docker_image_present(image))
    return 0


def start_redis(env: dict[str, str]) -> str:
    configured_url = env.get("CES_REDIS_URL") or env.get("EISIM_REDIS_URL")
    if configured_url:
        healthy, detail = redis_ping(configured_url)
        if not healthy:
            raise RuntimeError(
                f"Configured Redis endpoint {_redis_endpoint_label(configured_url)} is not usable: {detail}"
            )
        env["CES_REDIS_URL"] = configured_url
        env["EISIM_REDIS_URL"] = configured_url
        print(f"Using configured Redis at {_redis_endpoint_label(configured_url)}")
        return configured_url

    default_url = "redis://127.0.0.1:6379/0"
    healthy, detail = redis_ping(default_url)
    if healthy:
        env["CES_REDIS_URL"] = default_url
        env["EISIM_REDIS_URL"] = default_url
        print("Using compatible Redis at 127.0.0.1:6379/0")
        return default_url

    compose_url = _existing_compose_redis_url(env)
    if compose_url:
        compose_healthy, compose_detail = redis_ping(compose_url)
        if not compose_healthy:
            raise RuntimeError(
                f"Existing CES Redis at {_redis_endpoint_label(compose_url)} is not usable: {compose_detail}"
            )
        env["CES_REDIS_URL"] = compose_url
        env["EISIM_REDIS_URL"] = compose_url
        print(f"Using isolated CES Redis at {_redis_endpoint_label(compose_url)}")
        return compose_url

    if not command_exists("docker"):
        raise RuntimeError(
            "No compatible Redis is available and Docker cannot start the isolated CES Redis service"
        )

    redis_port = 6379 if not port_open("127.0.0.1", 6379) else _available_loopback_port()
    redis_url = f"redis://127.0.0.1:{redis_port}/0"
    compose_env = env.copy()
    compose_env["CES_REDIS_PORT"] = str(redis_port)
    if redis_port != 6379:
        print(
            "Port 6379 belongs to an incompatible Redis service "
            f"({detail}); starting isolated CES Redis on {redis_port}."
        )
    else:
        print("Starting isolated CES Redis with docker compose...")
    result = run(["docker", "compose", "up", "-d", "redis"], env=compose_env, capture=True)
    if result.returncode != 0:
        raise RuntimeError(f"Could not start CES Redis: {(result.stdout or '').strip()}")

    deadline = time.monotonic() + 15.0
    last_detail = "not ready"
    while time.monotonic() < deadline:
        healthy, last_detail = redis_ping(redis_url)
        if healthy:
            env["CES_REDIS_URL"] = redis_url
            env["EISIM_REDIS_URL"] = redis_url
            print(f"CES Redis ready at {_redis_endpoint_label(redis_url)}")
            return redis_url
        time.sleep(0.2)
    raise RuntimeError(f"CES Redis at {_redis_endpoint_label(redis_url)} did not become ready: {last_detail}")


def ensure_frontend_deps() -> None:
    if not (FRONTEND_DIR / "node_modules").is_dir():
        print("Installing frontend dependencies...")
        run(["npm", "ci"], cwd=FRONTEND_DIR, check=True)


def rq_command() -> list[str]:
    rq = shutil.which("rq")
    if rq:
        return [rq]
    return [sys.executable, "-m", "rq.cli"]


def rq_worker_commands(worker_class: str, queue_name: str, redis_url: str) -> tuple[list[str], list[str]]:
    prefix = rq_command() + ["worker", "--worker-class", worker_class, "--url"]
    return (
        prefix + [redis_url, queue_name],
        prefix + [_redis_endpoint_label(redis_url), queue_name],
    )


def spawn(
    name: str,
    cmd: list[str],
    *,
    cwd: Path,
    log_path: Path,
    env: Optional[dict[str, str]] = None,
    display_cmd: Optional[list[str]] = None,
) -> subprocess.Popen:
    log_path.parent.mkdir(parents=True, exist_ok=True)
    log_file = log_path.open("w", encoding="utf-8")
    print(f"Starting {name}: {' '.join(display_cmd or cmd)}")
    print(f"  log: {log_path}")
    return subprocess.Popen(
        cmd,
        cwd=str(cwd),
        env=env,
        stdout=log_file,
        stderr=subprocess.STDOUT,
        text=True,
    )


def terminate_processes(processes: Iterable[subprocess.Popen]) -> None:
    for proc in processes:
        if proc.poll() is None:
            proc.terminate()
    deadline = time.time() + 8
    for proc in processes:
        while proc.poll() is None and time.time() < deadline:
            time.sleep(0.2)
        if proc.poll() is None:
            proc.kill()


def start(args: argparse.Namespace) -> int:
    if args.check:
        check(args)

    image_missing = not docker_image_present(args.image)
    if args.build_image or (args.build_if_missing and image_missing):
        rc = build_image(args)
        if rc != 0:
            return rc
    elif image_missing:
        print(f"Simulator image {args.image} is missing. Run `make build-sim` or `./start_gui.sh --build-image`.")

    env = os.environ.copy()
    env.setdefault("OBJC_DISABLE_INITIALIZE_FORK_SAFETY", "YES")
    env["CES_NUM_WORKERS"] = str(args.workers)
    env["EISIM_NUM_WORKERS"] = str(args.workers)
    env.setdefault("CES_DOCKER_IMAGE", args.image)

    try:
        start_redis(env)
    except RuntimeError as exc:
        print(f"Redis startup failed: {exc}")
        return 1
    ensure_frontend_deps()

    processes: list[subprocess.Popen] = []

    backend_listen_host = "127.0.0.1"
    backend_port_in_use = port_open(backend_listen_host, args.backend_port)
    if backend_port_in_use:
        print(
            f"Backend port {args.backend_port} is already in use on {backend_listen_host}; "
            "skipping backend start."
        )
    else:
        backend_cmd = [sys.executable, "-m", "uvicorn", "main:app", "--host", args.backend_host, "--port", str(args.backend_port)]
        if args.reload:
            backend_cmd.append("--reload")
        processes.append(
            spawn(
                "backend",
                backend_cmd,
                cwd=BACKEND_DIR,
                log_path=BACKEND_DIR / "backend.log",
                env=env,
            )
        )

    queue_name = env.get("CES_QUEUE_NAME") or env.get("EISIM_QUEUE_NAME") or "ces_simulations"
    worker_class = env.get("CES_RQ_WORKER_CLASS") or env.get("EISIM_RQ_WORKER_CLASS") or "rq.worker.SimpleWorker"
    redis_url = env["CES_REDIS_URL"]
    worker_cmd_base, worker_display_cmd = rq_worker_commands(worker_class, queue_name, redis_url)
    for idx in range(1, args.workers + 1):
        worker_env = env.copy()
        worker_env["PYTHONPATH"] = "."
        processes.append(
            spawn(
                f"worker {idx}",
                worker_cmd_base,
                cwd=BACKEND_DIR,
                log_path=BACKEND_DIR / f"worker_{idx}.log",
                env=worker_env,
                display_cmd=worker_display_cmd,
            )
        )

    if not args.no_frontend:
        frontend_listen_host = "127.0.0.1"
        frontend_port_in_use = port_open(frontend_listen_host, args.frontend_port)
        if frontend_port_in_use:
            print(
                f"Frontend port {args.frontend_port} is already in use on {frontend_listen_host}; "
                "skipping frontend start."
            )
        else:
            processes.append(
                spawn(
                    "frontend",
                    ["npm", "run", "dev", "--", "--host", args.frontend_host, "--port", str(args.frontend_port)],
                    cwd=FRONTEND_DIR,
                    log_path=FRONTEND_DIR / "frontend.log",
                    env=env,
                )
            )

    RUNTIME_DIR.mkdir(parents=True, exist_ok=True)
    (RUNTIME_DIR / "ces_dev.pids").write_text(
        "\n".join(str(proc.pid) for proc in processes) + "\n",
        encoding="utf-8",
    )

    print("")
    print("CES local stack is starting")
    print(f"  Backend:  http://localhost:{args.backend_port}")
    if not args.no_frontend:
        print(f"  Frontend: http://localhost:{args.frontend_port}")
    print(f"  Workers:  {args.workers}")
    print("Press Ctrl+C to stop processes started by this command.")

    if not processes:
        print("No new processes were started (services may already be running).")
        return 0

    try:
        while True:
            exited = [proc for proc in processes if proc.poll() is not None]
            if exited:
                for proc in exited:
                    print(f"Process {proc.pid} exited with code {proc.returncode}")
                terminate_processes(processes)
                return 1
            time.sleep(1)
    except KeyboardInterrupt:
        print("\nStopping CES local stack...")
        terminate_processes(processes)
        return 0


def stop(_: argparse.Namespace) -> int:
    pid_file = RUNTIME_DIR / "ces_dev.pids"
    if not pid_file.exists():
        print("No CES pid file found.")
        return 0
    for raw in pid_file.read_text(encoding="utf-8").splitlines():
        try:
            os.kill(int(raw), signal.SIGTERM)
            print(f"Stopped process {raw}")
        except ProcessLookupError:
            pass
        except Exception as exc:
            print(f"Could not stop process {raw}: {exc}")
    pid_file.unlink(missing_ok=True)
    return 0


def status(args: argparse.Namespace) -> int:
    check(args)
    instance_file = RUNTIME_DIR / "backend_instance.json"
    print("")
    print(f"Backend instance file: {instance_file if instance_file.exists() else 'not found'}")
    ready = load_remote_targets()
    print(f"Remote ready targets:  {len(ready)}")
    for item in ready[-5:]:
        target = item.get("target", "unknown")
        runtime = item.get("runtime", "unknown")
        image = item.get("image") or item.get("sif_path") or "unknown"
        prepared = item.get("prepared_at", "unknown")
        print(f"  - {target} [{runtime}] {image} prepared_at={prepared}")
    return 0


def parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description="CES local development helper")
    p.set_defaults(func=check)
    p.add_argument("--image", default=os.getenv("CES_DOCKER_IMAGE", os.getenv("EISIM_DOCKER_IMAGE", get_default_image_from_config())))
    p.add_argument("--extra-tag", default="ces-sim:latest")
    p.add_argument("--maven-profile", default=os.getenv("CES_MAVEN_PROFILE", os.getenv("CES_ND4J_PROFILE", "auto")), choices=["auto", "native", "cpu", "cuda", "gpu"], help="ND4J/Maven profile; auto selects cuda when NVIDIA hardware is detected")

    sub = p.add_subparsers(dest="command")

    sub.add_parser("check", help="Check local prerequisites").set_defaults(func=check)
    sub.add_parser("status", help="Show local CES runtime status").set_defaults(func=status)
    sub.add_parser("stop", help="Stop processes started by this CLI").set_defaults(func=stop)

    build = sub.add_parser("build-image", help="Build the simulator Docker image")
    build.add_argument("--image", default=os.getenv("CES_DOCKER_IMAGE", os.getenv("EISIM_DOCKER_IMAGE", get_default_image_from_config())))
    build.add_argument("--extra-tag", default="ces-sim:latest")
    build.add_argument("--maven-profile", default=os.getenv("CES_MAVEN_PROFILE", os.getenv("CES_ND4J_PROFILE", "auto")), choices=["auto", "native", "cpu", "cuda", "gpu"])
    build.set_defaults(func=build_image)

    java = sub.add_parser("build-java", help="Build the Java simulator with automatic ND4J profile selection")
    java.add_argument("--maven-profile", default=os.getenv("CES_MAVEN_PROFILE", os.getenv("CES_ND4J_PROFILE", "auto")), choices=["auto", "native", "cpu", "cuda", "gpu"])
    java.add_argument("--skip-tests", action="store_true")
    java.set_defaults(func=build_java)

    tag = sub.add_parser("tag-image", help="Tag simulator image with CES version and git revision")
    tag.add_argument("--image", default=os.getenv("CES_DOCKER_IMAGE", os.getenv("EISIM_DOCKER_IMAGE", get_default_image_from_config())))
    tag.add_argument("--tag", default="")
    tag.add_argument("--version", default="")
    tag.add_argument("--revision", default="")
    tag.set_defaults(func=tag_image)

    push = sub.add_parser("push-image", help="Push a tagged simulator image to a registry")
    push.add_argument("--image", default=os.getenv("CES_DOCKER_IMAGE", os.getenv("EISIM_DOCKER_IMAGE", get_default_image_from_config())))
    push.add_argument("--tag", default="")
    push.set_defaults(func=push_image)

    remote = sub.add_parser("remote-prepare", help="Build, transfer/push, verify, and mark a remote target ready")
    remote.add_argument("--image", default=os.getenv("CES_DOCKER_IMAGE", os.getenv("EISIM_DOCKER_IMAGE", get_default_image_from_config())))
    remote.add_argument("--extra-tag", default="ces-sim:latest")
    remote.add_argument("--maven-profile", default=os.getenv("CES_MAVEN_PROFILE", os.getenv("CES_ND4J_PROFILE", "auto")), choices=["auto", "native", "cpu", "cuda", "gpu"])
    remote.add_argument("--target", required=True, help="SSH host alias or hostname")
    remote.add_argument("--user", default="", help="SSH username when not using ~/.ssh/config")
    remote.add_argument("--ssh-key", default="", help="SSH identity key path")
    remote.add_argument("--bastion", default="", help="Optional bastion host")
    remote.add_argument("--bastion-user", default="", help="Optional bastion username")
    remote.add_argument("--bastion-port", default="", help="Optional bastion SSH port")
    remote.add_argument("--use-ssh-config", action="store_true", help="Treat --target as a configured SSH host alias")
    remote.add_argument("--runtime", choices=["docker", "apptainer"], default="docker")
    remote.add_argument("--transport", choices=["auto", "ssh", "registry", "sif", "none"], default="auto")
    remote.add_argument("--remote-dir", default="", help="Remote CES root used by run jobs")
    remote.add_argument("--tag", default="", help="Immutable image tag to prepare; defaults to <image>:<version>-<commit>")
    remote.add_argument("--version", default="", help="CES version label/tag component")
    remote.add_argument("--revision", default="", help="Git revision label/tag component")
    remote.add_argument("--build", action=argparse.BooleanOptionalAction, default=True, help="Build local image before preparing remote")
    remote.add_argument("--push", action="store_true", help="Push immutable image tag before remote pull")
    remote.add_argument("--sudo", action="store_true", help="Use passwordless sudo for remote Docker commands")
    remote.add_argument("--sif-path", default="", help="Remote SIF path for Apptainer")
    remote.add_argument("--local-sif", default="", help="Local SIF file to rsync for Apptainer")
    remote.add_argument("--container-source", default="", help="Apptainer pull source, for example docker://registry/org/ces-sim:tag")
    remote.add_argument("--apptainer-executable", default="", help="Remote Apptainer/Singularity command override")
    remote.set_defaults(func=prepare_remote)

    start_p = sub.add_parser("start", help="Start Redis, backend, workers, and frontend")
    start_p.add_argument("--image", default=os.getenv("CES_DOCKER_IMAGE", os.getenv("EISIM_DOCKER_IMAGE", get_default_image_from_config())))
    start_p.add_argument("--extra-tag", default="ces-sim:latest")
    start_p.add_argument("--maven-profile", default=os.getenv("CES_MAVEN_PROFILE", os.getenv("CES_ND4J_PROFILE", "auto")), choices=["auto", "native", "cpu", "cuda", "gpu"])
    start_p.add_argument("--build-image", action="store_true", help="Build simulator image before starting")
    start_p.add_argument("--build-if-missing", action="store_true", help="Build simulator image only when missing")
    start_p.add_argument("--check", action="store_true", help="Run prerequisite checks before starting")
    start_p.add_argument("--workers", type=int, default=int(os.getenv("CES_NUM_WORKERS", os.getenv("EISIM_NUM_WORKERS", "4"))))
    start_p.add_argument("--backend-host", default="127.0.0.1")
    start_p.add_argument("--backend-port", type=int, default=8000)
    start_p.add_argument("--frontend-host", default="127.0.0.1")
    start_p.add_argument("--frontend-port", type=int, default=5173)
    start_p.add_argument("--no-frontend", action="store_true")
    start_p.add_argument("--reload", action="store_true")
    start_p.set_defaults(func=start)

    return p


def main() -> int:
    args = parser().parse_args()
    return int(args.func(args))


if __name__ == "__main__":
    raise SystemExit(main())
