"""HTTP surface for Auto-Tune."""
from __future__ import annotations

import asyncio

from fastapi import APIRouter, Body, HTTPException

from . import autotune


def create_router(hardware=None):
    """``hardware`` is an optional callable returning the detected machine.

    Tests and callers that already know the machine can pass one in; the
    default probes the real board on demand.
    """
    router = APIRouter(prefix="/api/autotune")

    async def _hardware() -> dict:
        if hardware is None:
            return await asyncio.to_thread(autotune.detect_hardware)
        return dict(hardware())

    @router.get("/profile")
    async def profile(goal: str = "balanced", mode: str = "t2v"):
        hw = await _hardware()
        return autotune.recommend(hw, mode=mode, goal=goal)

    @router.post("/recommend")
    async def recommend(body: dict = Body(default={})):
        if not isinstance(body, dict):
            raise HTTPException(400, "Invalid Auto-Tune request")
        hw = body.get("hardware")
        if not isinstance(hw, dict):
            hw = await _hardware()
        try:
            return autotune.recommend(
                hw,
                mode=body.get("mode", "t2v"),
                goal=body.get("goal", "balanced"),
                duration=body.get("duration"),
                quality=body.get("quality"),
                turbo_lora=body.get("turbo_lora"),
            )
        except (TypeError, ValueError) as exc:
            raise HTTPException(400, str(exc)) from exc

    return router
