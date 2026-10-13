"""API for immutable scientific protocol discovery and launch planning."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from services.scientific_workflows import (
    create_launch_plan,
    get_protocol,
    inspect_protocol,
    list_protocols,
)


router = APIRouter(prefix="/api/scientific-workflows", tags=["scientific-workflows"])


class InspectRequest(BaseModel):
    document: dict[str, Any]


class PlanRequest(BaseModel):
    protocol_id: str = Field(pattern=r"^[a-z0-9_]+$")
    expected_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    inputs: dict[str, Any] = Field(default_factory=dict)


@router.get("/protocols")
async def protocols() -> dict[str, Any]:
    records = list_protocols()
    summaries = [{key: value for key, value in record.items() if key != "document"} for record in records]
    return {"status": "success", "data": {"protocols": summaries}}


@router.get("/protocols/{protocol_id}")
async def protocol(protocol_id: str) -> dict[str, Any]:
    try:
        return {"status": "success", "data": get_protocol(protocol_id)}
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail="scientific protocol not found") from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/inspect")
async def inspect(request: InspectRequest) -> dict[str, Any]:
    try:
        return {"status": "success", "data": inspect_protocol(request.document)}
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/plan")
async def plan(request: PlanRequest) -> dict[str, Any]:
    try:
        value = create_launch_plan(
            request.protocol_id,
            request.expected_sha256,
            request.inputs,
        )
        return {"status": "success", "data": value}
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail="scientific protocol not found") from exc
    except (ValueError, RuntimeError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
