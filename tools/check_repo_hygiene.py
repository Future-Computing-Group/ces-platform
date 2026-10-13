#!/usr/bin/env python3
"""Fail fast when generated or local-only files are tracked by Git.

This check is intentionally conservative. A research codebase should keep source,
configuration examples, tests, and documentation in Git, while large experiment
outputs, logs, databases, local cluster targets, and secrets live outside the
repository or in an explicit external artifact store.
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from dataclasses import asdict, dataclass
from pathlib import Path, PurePosixPath
from typing import Iterable, Sequence


DEFAULT_MAX_LARGE_FILE_MIB = 20

ALLOWED_PATHS = {
    "gui/backend/.env.example",
    "docs/targets.example.json",
}

GENERATED_PREFIXES = (
    ".ces/runtime/",
    "ces_output/",
    "ces_models/",
    "EISim/EISim_output/",
    "gui/backend/data/",
    "gui/frontend/dist/",
    "ces_simulation_output/",
    "trained/",
)

GENERATED_COMPONENTS = {
    ".mypy_cache",
    ".pytest_cache",
    ".ruff_cache",
    "__pycache__",
    "node_modules",
    "target",
    "venv",
    ".venv",
}

GENERATED_BASENAMES = {
    ".DS_Store",
    ".Rhistory",
    "Thumbs.db",
}

GENERATED_SUFFIXES = (
    ".aux",
    ".bbl",
    ".blg",
    ".class",
    ".db",
    ".db-shm",
    ".db-wal",
    ".fdb_latexmk",
    ".fls",
    ".log",
    ".out",
    ".pyc",
    ".pyo",
    ".ser",
    ".sqlite",
    ".sqlite3",
    ".synctex.gz",
)

LOCAL_CONFIG_SUFFIXES = (
    ".local.json",
    ".local.yaml",
    ".local.yml",
)

SECRET_BASENAMES = {
    ".env",
    "credentials",
    "id_dsa",
    "id_ecdsa",
    "id_ed25519",
    "id_rsa",
    "operator_token",
}

SECRET_SUFFIXES = (
    ".pem",
    ".private-key",
)


@dataclass(frozen=True)
class HygieneViolation:
    path: str
    category: str
    reason: str


def normalize_path(path: str) -> str:
    """Return a repository-relative POSIX path."""
    normalized = path.replace("\\", "/")
    while normalized.startswith("./"):
        normalized = normalized[2:]
    return normalized


def collect_tracked_paths(repo_root: Path) -> list[str]:
    """Return tracked and non-ignored new paths under repo_root."""
    result = subprocess.run(
        ["git", "-C", str(repo_root), "ls-files", "--cached", "--others", "--exclude-standard", "-z"],
        check=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
    return [
        normalize_path(raw.decode("utf-8"))
        for raw in result.stdout.split(b"\0")
        if raw
    ]


def _has_generated_prefix(path: str) -> str | None:
    for prefix in GENERATED_PREFIXES:
        if path == prefix.rstrip("/") or path.startswith(prefix):
            return prefix
    return None


def _has_suffix(path: str, suffixes: Iterable[str]) -> str | None:
    lower_path = path.lower()
    for suffix in suffixes:
        if lower_path.endswith(suffix):
            return suffix
    return None


def check_path(path: str, repo_root: Path, max_large_file_bytes: int) -> list[HygieneViolation]:
    """Check one repository-relative path for hygiene violations."""
    normalized = normalize_path(path)
    if normalized in ALLOWED_PATHS:
        return []

    posix_path = PurePosixPath(normalized)
    parts = set(posix_path.parts)
    basename = posix_path.name
    violations: list[HygieneViolation] = []

    generated_prefix = _has_generated_prefix(normalized)
    if generated_prefix:
        violations.append(
            HygieneViolation(
                path=normalized,
                category="generated-artifact",
                reason=f"path is under generated/local-only prefix {generated_prefix}",
            )
        )

    generated_component = sorted(parts.intersection(GENERATED_COMPONENTS))
    if generated_component:
        violations.append(
            HygieneViolation(
                path=normalized,
                category="generated-artifact",
                reason=f"path contains generated component {generated_component[0]}",
            )
        )

    if basename in GENERATED_BASENAMES:
        violations.append(
            HygieneViolation(
                path=normalized,
                category="generated-artifact",
                reason=f"{basename} is local OS/tooling state",
            )
        )

    generated_suffix = _has_suffix(normalized, GENERATED_SUFFIXES)
    if generated_suffix:
        violations.append(
            HygieneViolation(
                path=normalized,
                category="generated-artifact",
                reason=f"path has generated suffix {generated_suffix}",
            )
        )

    local_config_suffix = _has_suffix(normalized, LOCAL_CONFIG_SUFFIXES)
    if local_config_suffix:
        violations.append(
            HygieneViolation(
                path=normalized,
                category="local-config",
                reason=f"path has local machine/cluster suffix {local_config_suffix}",
            )
        )

    if basename in SECRET_BASENAMES or _has_suffix(normalized, SECRET_SUFFIXES):
        violations.append(
            HygieneViolation(
                path=normalized,
                category="secret-risk",
                reason="path name indicates a local token, credential, or private key",
            )
        )

    if basename.startswith(".env.") and basename != ".env.example":
        violations.append(
            HygieneViolation(
                path=normalized,
                category="secret-risk",
                reason="environment files other than .env.example are local-only",
            )
        )

    absolute_path = repo_root / normalized
    if absolute_path.is_file() and absolute_path.stat().st_size > max_large_file_bytes:
        size_mib = absolute_path.stat().st_size / (1024 * 1024)
        violations.append(
            HygieneViolation(
                path=normalized,
                category="large-file",
                reason=f"tracked file is {size_mib:.1f} MiB; use an artifact store instead",
            )
        )

    return violations


def check_paths(
    paths: Sequence[str],
    repo_root: Path,
    max_large_file_bytes: int,
) -> list[HygieneViolation]:
    """Check a sequence of repository-relative paths."""
    violations: list[HygieneViolation] = []
    for path in paths:
        violations.extend(check_path(path, repo_root, max_large_file_bytes))
    return sorted(violations, key=lambda item: (item.path, item.category, item.reason))


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--repo-root",
        type=Path,
        default=Path(__file__).resolve().parents[1],
        help="Repository root. Defaults to the parent of the tools directory.",
    )
    parser.add_argument(
        "--max-large-file-mib",
        type=int,
        default=DEFAULT_MAX_LARGE_FILE_MIB,
        help="Maximum tracked file size before the check fails.",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        help="Emit violations as JSON.",
    )
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    repo_root = args.repo_root.resolve()
    max_large_file_bytes = args.max_large_file_mib * 1024 * 1024

    try:
        tracked_paths = collect_tracked_paths(repo_root)
    except subprocess.CalledProcessError as exc:
        sys.stderr.write(exc.stderr.decode("utf-8", errors="replace"))
        return 2

    violations = check_paths(tracked_paths, repo_root, max_large_file_bytes)
    if args.json:
        print(json.dumps([asdict(violation) for violation in violations], indent=2))
    elif violations:
        print("Repository hygiene check failed.")
        print("Remove these files from Git tracking or move them to an artifact store:")
        for violation in violations[:200]:
            print(f"- {violation.path}: {violation.reason}")
        if len(violations) > 200:
            print(f"- ... {len(violations) - 200} more violations omitted")

    return 1 if violations else 0


if __name__ == "__main__":
    raise SystemExit(main())
