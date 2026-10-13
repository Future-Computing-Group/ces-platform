from __future__ import annotations

import pytest

from services.config_adapter import ServerSpec


PROFILE = {
    "mode": "STATE_CONDITIONED_EMPIRICAL",
    "workload": "scalar",
    "scale": 4096,
    "seed": 17,
    "calibrationSha256": "a" * 64,
    "cpuMultipliers": [0.9, 1.1],
    "startupSeconds": [0.002, 0.004],
    "fallbackRuntimeSeconds": [0.001, 0.003],
    "stateBins": [{
        "activeWorkers": 1,
        "queued": False,
        "pressureBand": 0,
        "runtimeSeconds": [0.002, 0.005],
    }],
}


def test_state_conditioned_non_cpu_delay_is_preserved() -> None:
    assert ServerSpec(nonCpuDelayProfile=PROFILE).nonCpuDelayProfile == PROFILE


@pytest.mark.parametrize(
    ("field", "value"),
    [("cpuMultipliers", [0, 1]),
     ("startupSeconds", []),
     ("stateBins", []),
     ("stateBins", [{"activeWorkers": -1, "queued": False,
                      "pressureBand": 0, "runtimeSeconds": [0.1]}])],
)
def test_invalid_state_conditioned_non_cpu_delay_fails(field: str, value: object) -> None:
    with pytest.raises(ValueError):
        ServerSpec(nonCpuDelayProfile={**PROFILE, field: value})


def test_delay_collection_and_joint_markov_mode_are_supported() -> None:
    second = {**PROFILE, "workload": "image"}
    spec = ServerSpec(nonCpuDelayProfiles=[PROFILE, second], swapCapacityMiB=128)
    assert spec.nonCpuDelayProfiles == [PROFILE, second]
    markov = {
        "mode": "STATE_CONDITIONED_JOINT_MARKOV",
        "workload": "scalar", "scale": 1, "seed": 4,
        "calibrationSha256": "b" * 64, "transitionPersistence": 0.25,
        "jointSamples": [{"activeWorkers": 0, "queued": False, "pressureBand": 0,
                          "cpuMultiplier": 1.1, "startupSeconds": 0.01,
                          "runtimeSeconds": 0.02}],
    }
    assert ServerSpec(nonCpuDelayProfiles=[markov]).nonCpuDelayProfiles == [markov]
    with pytest.raises(ValueError, match="duplicate workload/scale"):
        ServerSpec(nonCpuDelayProfiles=[PROFILE, PROFILE])
    with pytest.raises(ValueError, match="either"):
        ServerSpec(nonCpuDelayProfile=PROFILE, nonCpuDelayProfiles=[second])
