"""Liveness endpoint."""

from fastapi import APIRouter

router = APIRouter()


@router.get("/healthz")
async def healthz() -> dict[str, str]:
    """Reports that the process is up and serving requests.

    This is a liveness check only. It does not check PostgreSQL or Redis.

    Returns:
        A body of ``{"status": "ok"}``.
    """
    return {"status": "ok"}
