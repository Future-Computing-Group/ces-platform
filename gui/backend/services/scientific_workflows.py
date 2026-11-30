"""Protocol discovery and fail-fast planning for scientific workflows.

The GUI must not translate a frozen research protocol into a collection of
editable controls.  This module keeps the protocol bytes as the authority and
only describes the operational arguments accepted by the existing runners.
It deliberately produces argv arrays rather than shell command strings.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterable
from urllib.parse import urlparse

REPO_ROOT = Path(__file__).resolve().parents[3]
EXPERIMENTS_ROOT = REPO_ROOT / "experiments"
RQ1_RUNNERS_ROOT = REPO_ROOT / "tools/rq1"


@dataclass(frozen=True)
class InputSpec:
    key: str
    flag: str
    label: str
    kind: str = "path"
    required: bool = True
    help: str = ""
    default: str = ""


@dataclass(frozen=True)
class RunnerSpec:
    script: str
    inputs: tuple[InputSpec, ...]
    note: str


COMMON_CLASSES = InputSpec(
    "classes",
    "--classes",
    "Compiled Java classes",
    help="Isolated compiled CES classes directory.",
)
COMMON_DEPENDENCIES = InputSpec(
    "dependencies",
    "--dependencies",
    "Dependency directory",
    help="Pinned Java dependency directory.",
)
COMMON_JAVA = InputSpec(
    "java",
    "--java",
    "Java executable",
    kind="executable",
    default="java",
    help="Pinned Java executable used by the protocol runner.",
)
COMMON_OUTPUT = InputSpec(
    "output",
    "--output",
    "Campaign output",
    kind="output_path",
    help="Campaign directory. Existing directories are accepted only for runners with an explicit resume contract.",
)
COMMON_ENDPOINT = InputSpec(
    "endpoint",
    "--endpoint",
    "Physical-agent endpoint",
    kind="url",
    help="HTTP(S) endpoint of the measured physical agent.",
)
COMMON_TOKEN_FILE = InputSpec(
    "token_file",
    "--token-file",
    "Token file",
    kind="secret_path",
    help="Local file containing the bearer token. Its contents are never returned or stored in the plan.",
)


RUNNERS: dict[str, RunnerSpec] = {
    "rq1_resource_aware_protocol": RunnerSpec(
        "run_rq1_confirmatory_v2.py",
        (
            COMMON_OUTPUT,
            InputSpec("development", "--development", "Development evidence"),
            COMMON_ENDPOINT,
            COMMON_TOKEN_FILE,
            COMMON_CLASSES,
            COMMON_JAVA,
        ),
        "Resource-aware confirmatory execution using frozen development evidence.",
    ),
    "rq1_covariate_protocol": RunnerSpec(
        "run_rq1_covariate_campaign.py",
        (
            COMMON_OUTPUT,
            InputSpec("development", "--development", "Development evidence"),
            COMMON_ENDPOINT,
            COMMON_TOKEN_FILE,
            COMMON_CLASSES,
            InputSpec(
                "dependencies",
                "--dependencies",
                "Dependency directory",
                required=False,
                help="Pinned Java dependencies; omitted only when the runner's sibling-lib default is intentional.",
            ),
            COMMON_JAVA,
        ),
        "Covariate-aware physical collection and simulator replay.",
    ),
    "rq1_directional_path_protocol": RunnerSpec(
        "run_rq1_covariate_campaign.py",
        (
            COMMON_OUTPUT,
            InputSpec("development", "--development", "Development evidence"),
            COMMON_ENDPOINT,
            COMMON_TOKEN_FILE,
            COMMON_CLASSES,
            InputSpec(
                "dependencies",
                "--dependencies",
                "Dependency directory",
                required=False,
                help="Pinned Java dependencies; omitted only when the runner's sibling-lib default is intentional.",
            ),
            COMMON_JAVA,
        ),
        "Directional path protocol executed by the covariate campaign runner.",
    ),
    "rq1_joint_markov_protocol": RunnerSpec(
        "run_rq1_joint_markov_replay.py",
        (
            InputSpec("evidence", "--evidence", "Calibration evidence"),
            COMMON_OUTPUT,
            COMMON_CLASSES,
            COMMON_JAVA,
            InputSpec(
                "freeze_only",
                "--freeze-only",
                "Freeze only",
                kind="boolean",
                required=False,
            ),
        ),
        "Offline joint-Markov replay. Freeze-only creates the calibration without evaluation.",
    ),
    "rq1_v10_network_evaluation_protocol": RunnerSpec(
        "run_rq1_v10_network_pilot.py",
        (
            COMMON_OUTPUT,
            InputSpec("v9_results", "--v9-results", "Sealed V9 results"),
            COMMON_CLASSES,
            COMMON_DEPENDENCIES,
            COMMON_JAVA,
            InputSpec(
                "limit_cells",
                "--limit-cells",
                "Pilot cell limit",
                kind="positive_integer",
                required=False,
            ),
        ),
        "Development-only controlled-network pilot; the protocol forbids publication claims.",
    ),
    "rq1_v12_compute_replay_protocol": RunnerSpec(
        "run_rq1_v12_compute_holdout.py",
        (
            COMMON_OUTPUT,
            InputSpec(
                "calibration_source",
                "--calibration-source",
                "Frozen calibration source",
            ),
            COMMON_ENDPOINT,
            COMMON_TOKEN_FILE,
            COMMON_CLASSES,
            COMMON_DEPENDENCIES,
            COMMON_JAVA,
        ),
        "Frozen server-arrival compute holdout.",
    ),
    "rq1_v11_compute_oracle_protocol": RunnerSpec(
        "rq1_compute_oracle_replay.py",
        (
            InputSpec("source", "--source", "Sealed V9 campaign"),
            COMMON_OUTPUT,
        ),
        "Offline attribution replay. This is an oracle diagnostic, not a deployable prediction.",
    ),
    "rq1_v13_compute_replay_protocol": RunnerSpec(
        "run_rq1_v13_development.py",
        (
            InputSpec("source", "--source", "V9 development source"),
            COMMON_OUTPUT,
            COMMON_CLASSES,
            COMMON_DEPENDENCIES,
            COMMON_JAVA,
        ),
        "Development calibration only. The protocol is not frozen for a holdout.",
    ),
}


def _sha256(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()


def _protocol_state(document: dict[str, Any]) -> str:
    status = str(document.get("status", "")).upper()
    if "DEVELOPMENT" in status or document.get("frozenBeforeHoldout") is False:
        return "development"
    if (
        document.get("frozenBeforeHoldout") is True
        or document.get("frozenBeforeEvaluation") is True
    ):
        return "frozen"
    if document.get("promotionRule") or document.get("failurePolicy"):
        return "registered"
    return "legacy"


def _claim_boundary(document: dict[str, Any]) -> str:
    for key in (
        "claimBoundary",
        "scientificBoundary",
        "promotionRule",
        "failurePolicy",
    ):
        value = document.get(key)
        if isinstance(value, str) and value.strip():
            return value.strip()
    return "No explicit claim boundary is recorded in this protocol."


def _dimension_summary(document: dict[str, Any]) -> list[dict[str, Any]]:
    dimensions: list[dict[str, Any]] = []
    applications = document.get("applications")
    if isinstance(applications, dict):
        cells = sum(
            len(value) if isinstance(value, list) else 1
            for value in applications.values()
        )
        dimensions.append({"label": "Application/size strata", "value": cells})
    for key, label in (
        ("loads", "Offered loads"),
        ("scenarios", "Scenarios"),
        ("timeBlocks", "Time blocks"),
    ):
        value = document.get(key)
        if isinstance(value, list):
            dimensions.append({"label": label, "value": len(value)})
    for section_name in ("calibration", "evaluation", "holdout"):
        section = document.get(section_name)
        if not isinstance(section, dict):
            continue
        for key in ("tracesPerStratum", "tasksPerTrace", "seedBase"):
            if key in section:
                label = re.sub(r"(?<!^)(?=[A-Z])", " ", key).lower()
                dimensions.append(
                    {"label": f"{section_name.title()} {label}", "value": section[key]}
                )
    return dimensions[:8]


def _serialize_input(spec: InputSpec) -> dict[str, Any]:
    return {
        "key": spec.key,
        "flag": spec.flag,
        "label": spec.label,
        "kind": spec.kind,
        "required": spec.required,
        "help": spec.help,
        "default": spec.default,
    }


def _record(path: Path) -> dict[str, Any]:
    raw = path.read_bytes()
    document = json.loads(raw)
    protocol_id = path.stem
    runner = RUNNERS.get(protocol_id)
    return {
        "id": protocol_id,
        "filename": path.name,
        "schema": str(document.get("schema", "unknown")),
        "version": str(document.get("version", "")),
        "sha256": _sha256(raw),
        "state": _protocol_state(document),
        "claim_boundary": _claim_boundary(document),
        "dimensions": _dimension_summary(document),
        "runner": (
            {
                "script": runner.script,
                "note": runner.note,
                "inputs": [_serialize_input(item) for item in runner.inputs],
            }
            if runner
            else None
        ),
        "document": document,
    }


def list_protocols() -> list[dict[str, Any]]:
    records = [
        _record(path) for path in sorted(EXPERIMENTS_ROOT.glob("*_protocol.json"))
    ]
    return sorted(records, key=lambda item: item["filename"], reverse=True)


def get_protocol(protocol_id: str) -> dict[str, Any]:
    if not re.fullmatch(r"[a-z0-9_]+", protocol_id):
        raise ValueError("invalid protocol identifier")
    path = EXPERIMENTS_ROOT / f"{protocol_id}.json"
    if not path.is_file():
        raise FileNotFoundError(protocol_id)
    return _record(path)


def inspect_protocol(document: Any) -> dict[str, Any]:
    if not isinstance(document, dict):
        raise ValueError("protocol must be a JSON object")
    schema = document.get("schema")
    if not isinstance(schema, str) or not schema.startswith("ces-"):
        raise ValueError("protocol schema must be a CES schema identifier")
    canonical = json.dumps(
        document, sort_keys=True, separators=(",", ":"), ensure_ascii=False
    ).encode()
    return {
        "schema": schema,
        "version": str(document.get("version", "")),
        "sha256": _sha256(canonical),
        "state": _protocol_state(document),
        "claim_boundary": _claim_boundary(document),
        "dimensions": _dimension_summary(document),
        "registered": False,
        "runner": None,
        "document": document,
    }


def _validate_path(value: str, *, secret: bool = False) -> str | None:
    path = Path(value).expanduser()
    if not path.exists():
        return "does not exist"
    if secret and not path.is_file():
        return "must be a regular file"
    return None


def _validate_inputs(
    specs: Iterable[InputSpec], inputs: dict[str, Any]
) -> list[dict[str, str]]:
    issues: list[dict[str, str]] = []
    for spec in specs:
        raw = inputs.get(spec.key, spec.default)
        value = str(raw).strip() if raw is not None else ""
        if spec.kind == "boolean":
            continue
        if spec.required and not value:
            issues.append(
                {"field": spec.key, "message": "required operational input is missing"}
            )
            continue
        if not value:
            continue
        problem: str | None = None
        if spec.kind in {"path", "secret_path"}:
            problem = _validate_path(value, secret=spec.kind == "secret_path")
        elif spec.kind == "output_path":
            parent = Path(value).expanduser().parent
            if not parent.exists():
                problem = "parent directory does not exist"
            elif not os.access(parent, os.W_OK):
                problem = "parent directory is not writable"
        elif spec.kind == "url":
            parsed = urlparse(value)
            if parsed.scheme not in {"http", "https"} or not parsed.netloc:
                problem = "must be an absolute HTTP(S) URL"
        elif spec.kind == "executable":
            if os.sep in value:
                problem = _validate_path(value)
            elif shutil.which(value) is None:
                problem = "executable is not available on the backend host"
        elif spec.kind == "positive_integer":
            try:
                if int(value) <= 0:
                    raise ValueError
            except ValueError:
                problem = "must be a positive integer"
        if problem:
            issues.append({"field": spec.key, "message": problem})
    return issues


def create_launch_plan(
    protocol_id: str,
    expected_sha256: str,
    inputs: dict[str, Any],
) -> dict[str, Any]:
    protocol = get_protocol(protocol_id)
    if expected_sha256 != protocol["sha256"]:
        raise ValueError("protocol changed after selection; reload it before planning")
    runner = RUNNERS.get(protocol_id)
    if runner is None:
        raise ValueError("this registered protocol has no managed runner mapping")
    script_path = RQ1_RUNNERS_ROOT / runner.script
    if not script_path.is_file():
        raise RuntimeError(f"registered runner is missing: {runner.script}")
    issues = _validate_inputs(runner.inputs, inputs)
    argv = [str(REPO_ROOT / ".venv" / "bin" / "python")]
    if not Path(argv[0]).is_file():
        argv[0] = shutil.which("python3") or "python3"
    argv.append(str(script_path))
    redacted_argv = list(argv)
    for spec in runner.inputs:
        raw = inputs.get(spec.key, spec.default)
        if spec.kind == "boolean":
            if raw is True:
                argv.append(spec.flag)
                redacted_argv.append(spec.flag)
            continue
        value = str(raw).strip() if raw is not None else ""
        if not value:
            continue
        argv.extend((spec.flag, value))
        redacted_argv.extend(
            (spec.flag, "<token-file>" if spec.kind == "secret_path" else value)
        )
    # Every mapped runner accepts --protocol or has the selected protocol as
    # its fixed default. Supplying it when supported is encoded explicitly.
    supports_protocol_flag = protocol_id not in {
        "rq1_confirmatory_protocol",
        "rq1_joint_markov_protocol",
        "rq1_v10_network_evaluation_protocol",
    }
    if supports_protocol_flag:
        protocol_path = str(EXPERIMENTS_ROOT / protocol["filename"])
        argv.extend(("--protocol", protocol_path))
        redacted_argv.extend(("--protocol", protocol_path))
    return {
        "schema": "ces-scientific-workflow-plan/v1",
        "valid": not issues,
        "issues": issues,
        "protocol": {
            key: protocol[key]
            for key in ("id", "schema", "version", "sha256", "state", "claim_boundary")
        },
        "runner": runner.script,
        "argv": argv if not issues else [],
        "display_argv": redacted_argv if not issues else [],
        "launch_supported": False,
        "launch_note": (
            "The plan is validated and argument-safe. Execution remains with the existing "
            "campaign controller so its resume, retention, and failure policy stays authoritative."
        ),
    }
