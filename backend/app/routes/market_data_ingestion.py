"""Control endpoints for managed multi-symbol, read-only Kite CLI ingestion."""
from __future__ import annotations

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from ..data.kite_cli_ingestion import kite_cli_ingestion

router = APIRouter(prefix="/api/kite-cli/ingestion", tags=["kite-cli-ingestion"])


class IngestionSymbols(BaseModel):
    symbols: list[str] = Field(min_length=1, max_length=20)


@router.get("/status")
def ingestion_status():
    return kite_cli_ingestion.status()


@router.post("/start")
def start_ingestion(payload: IngestionSymbols):
    try:
        return kite_cli_ingestion.start(payload.symbols)
    except ValueError as exc:
        raise HTTPException(400, str(exc))


@router.post("/stop")
def stop_ingestion(payload: IngestionSymbols | None = None):
    return kite_cli_ingestion.stop(payload.symbols if payload else None)
