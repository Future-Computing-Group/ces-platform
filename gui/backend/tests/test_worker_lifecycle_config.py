"""Unsupported lifecycle contracts must never disappear in GUI conversion."""

from typing import Any

import pytest

from services.config_adapter import ConfigAdapter


@pytest.mark.parametrize(
    "data",
    [
        {
            "version": "1.0",
            "simulation": {},
            "infrastructure": {"serverClasses": {"edge": {"workerLifecycle": {}}}},
        },
        {
            "version": "1.0",
            "simulation": {},
            "infrastructure": {"cloud": {"workerLifecycle": {}}},
        },
        {"heterogeneous_config": {"server_classes": [{"workerLifecycle": {}}]}},
    ],
)
def test_adapter_rejects_unsupported_contract(data: dict[str, Any]) -> None:
    with pytest.raises(ValueError, match="analytical direct-JSON"):
        ConfigAdapter.from_dict(data)


def test_ordinary_configuration_remains_supported() -> None:
    assert ConfigAdapter.from_dict({"version": "1.0", "simulation": {}})
    assert ConfigAdapter.from_dict({"duration": 60})
