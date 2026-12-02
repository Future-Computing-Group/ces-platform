from __future__ import annotations
import json
import pytest
from tools.network.canonical_http_send_log import decode


def record(i: int) -> dict:
    return dict(
        schema="ces-canonical-http-send/v1",
        taskId=100 + i,
        collectorRequestId=i,
        responseBytes=1048576,
        workerReleased=1.0,
        writeStarted=1.1,
        writeEnded=1.2,
    )


def test_adjacent_complete_records_are_preserved_without_rewriting_raw_evidence() -> (
    None
):
    first, second = record(1), record(2)
    text = json.dumps(first) + json.dumps(second) + "\n\n"
    assert decode(text) == [first, second]
    assert decode("\n" + json.dumps(first) + "\n" + json.dumps(second)) == [
        first,
        second,
    ]


@pytest.mark.parametrize("bad", ["garbage", "[]", '{"schema":"unknown"}', '{"x":NaN}'])
def test_unknown_or_corrupt_bytes_are_not_silently_discarded(bad: str) -> None:
    with pytest.raises(ValueError):
        decode(json.dumps(record(1)) + bad)


def test_duplicate_and_fragment_interleaving_are_rejected() -> None:
    text = json.dumps(record(1))
    with pytest.raises(ValueError, match="Duplicate"):
        decode(text + text)
    with pytest.raises(ValueError):
        decode(text[:40] + json.dumps(record(2)) + text[40:])
