"""Versioned, offline wake eligibility; no collector phase reconstruction."""

from __future__ import annotations

from bisect import bisect_left, bisect_right
from collections.abc import Iterable
import math
from typing import Any

Json = dict[str, Any]
SCHEMA = "ces-collector-poll-window-audit/v2"
OBSERVATIONS_SCHEMA = "ces-collector-poll-window-observations/v2"
WAKE_RULE = "strict-interior-arrival-and-notification/single-poll/v1"


def finite_clock(value: Any) -> bool:
    return type(value) in (int, float) and math.isfinite(value)


def require_single_observation_contract(traces: Iterable[Json]) -> None:
    traces = list(traces)
    measurement = {
        trace.get("contract", {}).get(
            "measurementContract", "legacy-inline-verification"
        )
        for trace in traces
    }
    if len(measurement) > 1:
        raise ValueError(
            "different verification/release measurement contracts cannot share a calibration"
        )
    contracts = {
        trace["collectorDiagnostics"].get("schema", "unknown")
        for trace in traces
        if trace.get("collectorDiagnostics") is not None
    }
    if SCHEMA in contracts and len(contracts) > 1:
        raise ValueError(
            "legacy and poll-window observation contracts cannot share a calibration"
        )


class PollWindowIndex:
    """Reject ambiguous boundaries rather than silently changing sample selection."""

    def __init__(self, polls: list[Json], workers: int) -> None:
        if (
            type(workers) is not int
            or workers < 1
            or not isinstance(polls, list)
            or not polls
        ):
            raise ValueError(
                "nonempty poll inventory and positive worker count required"
            )
        self.polls = polls
        self.starts: list[float] = []
        for index, poll in enumerate(polls):
            start, end = poll.get("started"), poll.get("returned")
            slots = poll.get("resultSlots")
            if (
                type(poll.get("pollId")) is not int
                or poll["pollId"] != index
                or not finite_clock(start)
                or not finite_clock(end)
                or start >= end
                or index > 0
                and polls[index - 1]["returned"] > start
                or type(poll.get("arrivalReadable")) is not bool
                or not isinstance(slots, list)
                or any(type(s) is not int or not 0 <= s < workers for s in slots)
                or len(set(slots)) != len(slots)
            ):
                raise ValueError("invalid poll-window inventory")
            self.starts.append(start)

    # Wake samples require arrival and notification to lie strictly inside
    # one poll with an arrival signal and no competing worker result.
    def candidate(
        self, released: float, notification_started: float
    ) -> tuple[int | None, float | None]:
        if (
            not finite_clock(released)
            or not finite_clock(notification_started)
            or notification_started < released
        ):
            raise ValueError("invalid arrival/notification bounds")
        left = max(0, bisect_left(self.starts, released) - 1)
        right = bisect_right(self.starts, released)
        containing = [
            p
            for p in self.polls[left:right]
            if p["started"] <= released <= p["returned"]
        ]
        if len(containing) > 1:
            raise ValueError("ambiguous poll-window boundary: multiple windows")
        if not containing:
            return None, None
        poll = containing[0]
        if (
            released in (poll["started"], poll["returned"])
            or notification_started == poll["returned"]
        ):
            raise ValueError("ambiguous poll-window clock boundary equality")
        eligible = (
            poll["started"] < released <= notification_started < poll["returned"]
            and poll["arrivalReadable"]
            and not poll["resultSlots"]
        )
        return (
            (poll["pollId"], poll["returned"] - released) if eligible else (None, None)
        )
