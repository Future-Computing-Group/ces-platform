from pathlib import Path

import pytest

from services import openshift_runner


def test_pvc_relative_path_requires_path_inside_mount(monkeypatch, tmp_path):
    pvc = tmp_path / "data"
    pvc.mkdir()
    target = pvc / "ces_output" / "revision" / "run" / "output"
    target.mkdir(parents=True)
    monkeypatch.setenv("CES_OPENSHIFT_PVC_MOUNT", str(pvc))

    assert (
        openshift_runner._pvc_relative_path(str(target))
        == "ces_output/revision/run/output"
    )

    outside = tmp_path / "outside"
    outside.mkdir()
    with pytest.raises(openshift_runner.OpenShiftRunnerError):
        openshift_runner._pvc_relative_path(str(outside))


def test_build_job_manifest_mounts_pvc_subpaths(monkeypatch):
    monkeypatch.setenv("CES_OPENSHIFT_NAMESPACE", "eisim-gui")
    monkeypatch.setenv("CES_OPENSHIFT_PVC_NAME", "eisim-backend-data")
    monkeypatch.setenv(
        "CES_OPENSHIFT_SIM_IMAGE",
        "image-registry.openshift-image-registry.svc:5000/eisim-gui/eisim-simulation:latest",
    )

    manifest = openshift_runner.build_job_manifest(
        experiment_id="0fa3d73e-0000-4000-8000-000000000000",
        config={
            "pricing_model": "DDPG",
            "server_count": 20,
            "device_count": 1000,
            "CES_CONFIG_JSON": '{"version":"1.0"}',
        },
        output_sub_path="ces_output/revision/manual/run/output",
        model_sub_path="ces_output/revision/manual/run/models",
    )

    assert manifest["kind"] == "Job"
    assert manifest["metadata"]["name"].startswith("ces-sim-0fa3d73e")
    container = manifest["spec"]["template"]["spec"]["containers"][0]
    assert container["image"].endswith("/eisim-simulation:latest")
    mounts = {
        mount["mountPath"]: mount["subPath"] for mount in container["volumeMounts"]
    }
    assert mounts["/tmp/ces/ces_output"] == "ces_output/revision/manual/run/output"
    assert mounts["/tmp/ces/ces_models"] == "ces_output/revision/manual/run/models"
    assert (
        manifest["spec"]["template"]["spec"]["volumes"][0]["persistentVolumeClaim"][
            "claimName"
        ]
        == "eisim-backend-data"
    )


def test_publication_job_uses_request_digest_instead_of_deployment_tag(monkeypatch):
    monkeypatch.setenv("CES_OPENSHIFT_NAMESPACE", "eisim-gui")
    monkeypatch.setenv(
        "CES_OPENSHIFT_SIM_IMAGE",
        "image-registry.openshift-image-registry.svc:5000/eisim-gui/eisim-simulation:latest",
    )
    digest = "a" * 64

    manifest = openshift_runner.build_job_manifest(
        experiment_id="publication-image",
        config={
            "pricing_model": "Fixed",
            "publication_evidence_required": True,
            "container_image": "ghcr.io/future-computing-group/ces-sim:ignored-tag",
            "container_digest": f"sha256:{digest}",
        },
        output_sub_path="output",
        model_sub_path="models",
    )

    container = manifest["spec"]["template"]["spec"]["containers"][0]
    assert container["image"] == (
        "ghcr.io/future-computing-group/ces-sim@sha256:" + digest
    )
    assert ":latest" not in container["image"]


def test_publication_job_rejects_mutable_or_conflicting_image_identity(monkeypatch):
    monkeypatch.setenv("CES_OPENSHIFT_NAMESPACE", "eisim-gui")
    base = {
        "pricing_model": "Fixed",
        "publication_evidence_required": True,
        "container_image": "registry.example/ces:latest",
    }
    with pytest.raises(
        openshift_runner.OpenShiftRunnerError,
        match="digest-pinned",
    ):
        openshift_runner.build_job_manifest(
            experiment_id="mutable-image",
            config=base,
            output_sub_path="output",
            model_sub_path="models",
        )

    conflicting = {
        **base,
        "container_image": "registry.example/ces@sha256:" + "1" * 64,
        "container_digest": "sha256:" + "2" * 64,
    }
    with pytest.raises(
        openshift_runner.OpenShiftRunnerError,
        match="does not match",
    ):
        openshift_runner.build_job_manifest(
            experiment_id="conflicting-image",
            config=conflicting,
            output_sub_path="output",
            model_sub_path="models",
        )


def test_job_adds_only_valid_configured_image_pull_secret_names(monkeypatch):
    monkeypatch.setenv("CES_OPENSHIFT_NAMESPACE", "eisim-gui")
    monkeypatch.setenv(
        "CES_OPENSHIFT_SIM_IMAGE_PULL_SECRETS",
        "ces-runtime-pull,shared.registry-1",
    )
    manifest = openshift_runner.build_job_manifest(
        experiment_id="pull-secret",
        config={"pricing_model": "Fixed"},
        output_sub_path="output",
        model_sub_path="models",
    )
    pod_spec = manifest["spec"]["template"]["spec"]
    assert pod_spec["imagePullSecrets"] == [
        {"name": "ces-runtime-pull"},
        {"name": "shared.registry-1"},
    ]
    assert all(set(item) == {"name"} for item in pod_spec["imagePullSecrets"])

    monkeypatch.setenv("CES_OPENSHIFT_SIM_IMAGE_PULL_SECRETS", "Not_Valid")
    with pytest.raises(openshift_runner.OpenShiftRunnerError, match="invalid"):
        openshift_runner.build_job_manifest(
            experiment_id="bad-secret-name",
            config={"pricing_model": "Fixed"},
            output_sub_path="output",
            model_sub_path="models",
        )


def test_build_job_manifest_clamps_resources_for_openshift_quota(monkeypatch):
    monkeypatch.setenv("CES_OPENSHIFT_NAMESPACE", "eisim-gui")
    monkeypatch.setenv("CES_OPENSHIFT_JOB_MAX_CPU", "1.4")
    monkeypatch.setenv("CES_OPENSHIFT_JOB_MAX_MEMORY_MB", "8192")

    manifest = openshift_runner.build_job_manifest(
        experiment_id="resource-clamp",
        config={
            "pricing_model": "DDPG",
            "server_count": 20,
            "device_count": 1000,
            "duration": 60,
            "iterations": 1,
        },
        output_sub_path="output",
        model_sub_path="models",
    )

    resources = manifest["spec"]["template"]["spec"]["containers"][0]["resources"]
    assert resources["requests"] == {"cpu": "1.4", "memory": "8192Mi"}
    assert resources["limits"] == {"cpu": "1.4", "memory": "8192Mi"}


def test_kubernetes_resource_quantity_parsing():
    assert openshift_runner._cpu_millis("1.4") == 1400
    assert openshift_runner._cpu_millis("350m") == 350
    assert openshift_runner._memory_bytes("8Gi") == 8192 * 1024**2
    assert openshift_runner._memory_bytes("384Mi") == 384 * 1024**2


def test_quota_admission_fails_before_job_creation(monkeypatch):
    monkeypatch.setenv("CES_OPENSHIFT_NAMESPACE", "eisim-gui")
    manifest = openshift_runner.build_job_manifest(
        experiment_id="quota-failure",
        config={"pricing_model": "Fixed", "resource_mode": "auto"},
        output_sub_path="output",
        model_sub_path="models",
    )

    def fake_request(method, path, body=None):
        assert method == "GET"
        if path.endswith("/resourcequotas"):
            return {"items": []}
        if path.endswith("/appliedclusterresourcequotas"):
            return {
                "items": [
                    {
                        "metadata": {"name": "shared-project"},
                        "status": {
                            "total": {
                                "hard": {"limits.cpu": "4", "limits.memory": "16Gi"},
                                "used": {
                                    "limits.cpu": "3500m",
                                    "limits.memory": "12Gi",
                                },
                            }
                        },
                    }
                ]
            }
        raise AssertionError(path)

    monkeypatch.setattr(openshift_runner, "_request", fake_request)
    with pytest.raises(
        openshift_runner.OpenShiftRunnerError, match="quota admission"
    ) as exc:
        openshift_runner._validate_job_quota("eisim-gui", manifest)
    assert "500m CPU available" in str(exc.value)
    assert "4096 MiB memory available" in str(exc.value)


def test_pod_creation_timeout_includes_openshift_warning(monkeypatch):
    monkeypatch.setenv("CES_OPENSHIFT_POD_START_TIMEOUT_SECONDS", "1")
    calls = {"pods": 0}

    def fake_request(method, path, body=None):
        if "/pods?" in path:
            calls["pods"] += 1
            return {"items": []}
        if "/events?" in path:
            return {
                "items": [
                    {
                        "type": "Warning",
                        "reason": "FailedCreate",
                        "message": "exceeded quota: shared-project",
                        "lastTimestamp": "2026-08-12T10:00:00Z",
                    }
                ]
            }
        raise AssertionError(path)

    monotonic_values = iter([0.0, 0.0, 2.0])
    monkeypatch.setattr(openshift_runner, "_request", fake_request)
    monkeypatch.setattr(
        openshift_runner.time, "monotonic", lambda: next(monotonic_values)
    )
    monkeypatch.setattr(openshift_runner.time, "sleep", lambda _seconds: None)

    with pytest.raises(openshift_runner.OpenShiftRunnerError, match="exceeded quota"):
        openshift_runner._wait_for_job_pod("eisim-gui", "ces-sim-timeout")
    assert calls["pods"] == 1


def test_prepare_job_inputs_only_stages_outputs_and_pretrained(monkeypatch, tmp_path):

    pvc = tmp_path / "pvc"
    output_dir = pvc / "ces_output" / "revision" / "case" / "output"
    model_dir = pvc / "ces_output" / "revision" / "case" / "models"
    pretrained = (
        pvc / "trained" / "case" / "models" / "checkpoint" / "scenario_1" / "dc1"
    )
    pretrained.mkdir(parents=True)
    (pretrained / "actor.zip").write_text("actor", encoding="utf-8")

    monkeypatch.setenv("CES_OPENSHIFT_PVC_MOUNT", str(pvc))

    output_sub, model_sub = openshift_runner.prepare_job_inputs(
        experiment_id="exp-1",
        config={
            "pricing_model": "DDPG",
            "pretrained_model_path": str(pretrained.parents[1]),
        },
        output_dir=str(output_dir),
        model_dir=str(model_dir),
    )

    assert output_sub == "ces_output/revision/case/output"
    assert model_sub == "ces_output/revision/case/models"
    assert not (pvc / "openshift_jobs").exists()
    assert (model_dir / "scenario_1" / "dc1" / "actor.zip").is_file()
    assert (model_dir / "scenario_1" / "server-0").exists()


@pytest.mark.parametrize("field", ["container_image", "docker_image"])
def test_auto_laptop_image_uses_cluster_runtime(monkeypatch, field):
    monkeypatch.setenv("CES_OPENSHIFT_SIM_IMAGE", "registry.cluster/ces:latest")
    assert (
        openshift_runner._job_image({field: "ces-sim:latest"})
        == "registry.cluster/ces:latest"
    )
    assert (
        openshift_runner._job_image(
            {field: "ces-sim:latest", "runtime_artifact_mode": "advanced"}
        )
        == "ces-sim:latest"
    )


@pytest.mark.parametrize(
    "reason", ["ErrImagePull", "ImagePullBackOff", "CreateContainerConfigError"]
)
def test_run_job_reports_startup_failure_and_cleans_up(monkeypatch, reason):
    monkeypatch.setattr(
        openshift_runner, "prepare_job_inputs", lambda **kwargs: ("output", "models")
    )
    monkeypatch.setattr(openshift_runner, "_namespace", lambda: "eisim-gui")
    monkeypatch.setattr(
        openshift_runner, "_validate_job_quota", lambda *args, **kwargs: None
    )
    monkeypatch.setattr(openshift_runner, "_wait_for_job_pod", lambda *args: "pod")
    monkeypatch.delenv("CES_OPENSHIFT_KEEP_JOBS", raising=False)
    requests = []

    def request(method, path, *args):
        requests.append((method, path))
        return {
            "status": {
                "containerStatuses": [
                    {
                        "name": "simulation",
                        "state": {
                            "waiting": {
                                "reason": reason,
                                "message": "registry denied image",
                            }
                        },
                    }
                ]
            }
        }

    monkeypatch.setattr(openshift_runner, "_request", request)
    monkeypatch.setattr(
        openshift_runner,
        "_log_request",
        lambda *args: pytest.fail("Logs requested before startup"),
    )
    with pytest.raises(openshift_runner.OpenShiftRunnerError, match=reason):
        openshift_runner.run_job(
            experiment_id="startup-test",
            config={"CES_CONFIG_JSON": "{}"},
            output_dir="/output",
            model_dir="/models",
            log=lambda line: None,
        )
    assert requests[-1][0] == "DELETE"


def test_termination_reason_is_captured_before_job_cleanup(monkeypatch):
    monkeypatch.setattr(
        openshift_runner, "prepare_job_inputs", lambda **kwargs: ("output", "models")
    )
    monkeypatch.setattr(openshift_runner, "_namespace", lambda: "eisim-gui")
    monkeypatch.setattr(
        openshift_runner, "_validate_job_quota", lambda *args, **kwargs: None
    )
    monkeypatch.setattr(openshift_runner, "_wait_for_job_pod", lambda *args: "pod")
    monkeypatch.setattr(openshift_runner, "_log_request", lambda *args: "")
    requests = []

    def request(method, path, *args):
        requests.append((method, path))
        return {
            "status": {
                "containerStatuses": [
                    {
                        "name": "simulation",
                        "state": {
                            "terminated": {"exitCode": 137, "reason": "OOMKilled"}
                        },
                    }
                ]
            }
        }

    monkeypatch.setattr(openshift_runner, "_request", request)
    lines = []
    code = openshift_runner.run_job(
        experiment_id="oom-test",
        config={},
        output_dir="/output",
        model_dir="/models",
        log=lines.append,
    )
    assert code == 137
    assert any("reason=OOMKilled" in line for line in lines)
    assert requests[-1][0] == "DELETE"
