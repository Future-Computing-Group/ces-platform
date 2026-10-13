"""Service-profile configuration must survive the backend contract unchanged."""
import json
from typing import Any

import pytest

from services.config_adapter import ConfigAdapter, ServerSpec

PROFILE = {
    'mode': 'EMPIRICAL', 'workload': 'scalar', 'seed': 42,
    'multipliers': [.8, 1, 1.3],
}


def test_profile_survives_json_round_trip_and_defaults_stay_absent() -> None:
    config = ConfigAdapter.from_dict({
        'version': '1.0', 'simulation': {},
        'infrastructure': {'serverClasses': {'edge': {
            'count': 1, 'serviceTimeProfile': PROFILE,
        }}},
    })
    output = json.loads(ConfigAdapter.to_json_for_java(config))
    assert output['infrastructure']['serverClasses']['edge']['serviceTimeProfile'] == PROFILE
    default = ConfigAdapter.from_dict({
        'version': '1.0', 'simulation': {},
        'infrastructure': {'serverClasses': {'edge': {'count': 1}}},
    })
    default_output = json.loads(ConfigAdapter.to_json_for_java(default))
    assert 'serviceTimeProfile' not in default_output['infrastructure']['serverClasses']['edge']


@pytest.mark.parametrize('field,value', [
    ('seed', True), ('seed', 1.5), ('multipliers', [0]),
    ('multipliers', [float('nan')]), ('mode', 'ignored'),
])
def test_invalid_profiles_fail_before_execution(field: str, value: Any) -> None:
    with pytest.raises(ValueError):
        ServerSpec(serviceTimeProfile={**PROFILE, field: value})


def test_workload_profile_collection_round_trips_and_rejects_ambiguity() -> None:
    image = {**PROFILE, 'workload': 'image', 'seed': 43}
    spec = ServerSpec(serviceTimeProfiles=[PROFILE, image])
    assert spec.serviceTimeProfiles == [PROFILE, image]
    with pytest.raises(ValueError, match='duplicate workload'):
        ServerSpec(serviceTimeProfiles=[PROFILE, PROFILE])
    scaled = {**PROFILE, 'scale': 2, 'seed': 44}
    assert ServerSpec(serviceTimeProfiles=[PROFILE, scaled]).serviceTimeProfiles == [PROFILE, scaled]
    with pytest.raises(ValueError, match='duplicate workload/scale'):
        ServerSpec(serviceTimeProfiles=[scaled, scaled])
    with pytest.raises(ValueError, match='either'):
        ServerSpec(serviceTimeProfile=PROFILE, serviceTimeProfiles=[image])

    config = ConfigAdapter.from_dict({
        'version': '1.0', 'simulation': {},
        'infrastructure': {'serverClasses': {'edge': {
            'count': 1, 'serviceTimeProfiles': [PROFILE, image],
        }}},
    })
    output = json.loads(ConfigAdapter.to_json_for_java(config))
    assert output['infrastructure']['serverClasses']['edge']['serviceTimeProfiles'] == [PROFILE, image]
