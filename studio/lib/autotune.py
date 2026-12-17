"""Auto-Tune: hardware-aware starting settings for H3 renders.

The Studio exposes many knobs (short edge, steps, sampler, acceleration,
duration). Picking them by hand is the main reason a first render either
runs out of memory or wastes a capable GPU. This module reads the machine
and returns one conservative starting point per goal.

Nothing here loads a model or touches the GPU: detection is board-level
(nvidia-smi) plus system RAM, and the policy is a plain table, so the same
input always produces the same recommendation.
"""
from __future__ import annotations

import math
import os
import shutil
import subprocess
from typing import Any

GOALS = ("draft", "balanced", "quality")

# Short edges accepted by the generator, weakest first.
QUALITY_LADDER = (352, 480, 608, 736, 768, 1088)

# Durations the generator accepts for a single clip.
DURATION_LADDER = (2, 3, 4, 5, 6, 8, 10, 15)

# tier -> baseline for the "balanced" goal.
#   quality      short edge in pixels
#   steps        sampler steps without a speed LoRA
#   turbo_steps  steps when a speed LoRA is applied
#   max_duration longest single clip that still fits
#   offload      "none" | "partial" | "full"
TIERS: tuple[dict[str, Any], ...] = (
    {"name": "entry", "min_vram": 0.0, "quality": 480, "steps": 10, "turbo_steps": 6,
     "max_duration": 4, "offload": "full", "sage": "off"},
    {"name": "compact", "min_vram": 10.0, "quality": 608, "steps": 12, "turbo_steps": 6,
     "max_duration": 5, "offload": "full", "sage": "off"},
    {"name": "mainstream", "min_vram": 14.0, "quality": 736, "steps": 14, "turbo_steps": 8,
     "max_duration": 6, "offload": "partial", "sage": "auto"},
    {"name": "performance", "min_vram": 22.0, "quality": 768, "steps": 18, "turbo_steps": 8,
     "max_duration": 10, "offload": "partial", "sage": "auto"},
    {"name": "workstation", "min_vram": 30.0, "quality": 1088, "steps": 20, "turbo_steps": 8,
     "max_duration": 15, "offload": "none", "sage": "on"},
)

# Reference-style renders (Ref2VA, face, v2v) keep more context in memory.
REFERENCE_MODES = ("ref", "face", "v2v", "continue")

# A machine with little system RAM pays for every offloaded block.
LOW_RAM_GB = 32.0


def _run(args: list[str], timeout: float = 6.0) -> str:
    binary = shutil.which(args[0])
    if not binary:
        return ""
    try:
        result = subprocess.run(
            [binary, *args[1:]],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
        )
    except (OSError, subprocess.SubprocessError):
        return ""
    return result.stdout or "" if result.returncode == 0 else ""


def _total_ram_gb() -> float | None:
    try:
        import psutil  # type: ignore

        return round(psutil.virtual_memory().total / (1024 ** 3), 1)
    except Exception:
        pass
    try:
        with open("/proc/meminfo", "r", encoding="utf-8") as handle:
            for line in handle:
                if line.startswith("MemTotal:"):
                    kb = float(line.split()[1])
                    return round(kb / (1024 ** 2), 1)
    except (OSError, ValueError, IndexError):
        pass
    return None


def detect_hardware() -> dict[str, Any]:
    """Board-level GPU plus system RAM, without importing torch."""
    info: dict[str, Any] = {
        "gpu_name": None,
        "vram_total_gb": None,
        "vram_free_gb": None,
        "driver": None,
        "compute_cap": None,
        "ram_total_gb": _total_ram_gb(),
        "cpu_threads": os.cpu_count() or None,
    }
    out = _run([
        "nvidia-smi",
        "--query-gpu=name,memory.total,memory.free,driver_version,compute_cap",
        "--format=csv,noheader,nounits",
    ])
    line = next((row.strip() for row in out.splitlines() if row.strip()), "")
    if line:
        parts = [part.strip() for part in line.split(",")]
        if len(parts) >= 5:
            info["gpu_name"] = parts[0] or None
            try:
                info["vram_total_gb"] = round(float(parts[1]) / 1024.0, 1)
            except ValueError:
                pass
            try:
                info["vram_free_gb"] = round(float(parts[2]) / 1024.0, 1)
            except ValueError:
                pass
            info["driver"] = parts[3] or None
            info["compute_cap"] = parts[4] or None
    return info


def pick_tier(vram_total_gb: float | None) -> dict[str, Any]:
    """Highest tier the board can hold. Unknown VRAM falls back to the safest."""
    if vram_total_gb is None or not math.isfinite(vram_total_gb) or vram_total_gb <= 0:
        return dict(TIERS[0])
    chosen = TIERS[0]
    for tier in TIERS:
        if vram_total_gb >= tier["min_vram"]:
            chosen = tier
    return dict(chosen)


def _nearest_allowed(value: int, ladder: tuple[int, ...], prefer: str) -> int:
    if prefer == "down":
        allowed = [item for item in ladder if item <= value]
        return max(allowed) if allowed else ladder[0]
    allowed = [item for item in ladder if item >= value]
    return min(allowed) if allowed else ladder[-1]


def _normalize_goal(goal: Any) -> str:
    text = str(goal or "balanced").strip().lower()
    return text if text in GOALS else "balanced"


def _normalize_mode(mode: Any) -> str:
    text = str(mode or "t2v").strip().lower()
    return text if text in ("t2v", "i2v", *REFERENCE_MODES) else "t2v"


def recommend(
    hardware: dict[str, Any] | None = None,
    *,
    mode: str = "t2v",
    goal: str = "balanced",
    duration: int | None = None,
    quality: int | None = None,
    turbo_lora: bool | None = None,
) -> dict[str, Any]:
    """Return one starting point plus the reasoning behind it.

    ``duration`` and ``quality`` are treated as requests: they are honoured
    when the tier allows them and clamped otherwise, so the caller can pass
    the user's current form values straight in.
    """
    hw = dict(hardware) if hardware is not None else detect_hardware()
    goal = _normalize_goal(goal)
    mode = _normalize_mode(mode)
    vram = hw.get("vram_total_gb")
    ram = hw.get("ram_total_gb")
    tier = pick_tier(vram)

    warnings: list[str] = []
    notes: list[str] = []

    if vram is None:
        warnings.append("No NVIDIA GPU was detected; these settings assume the smallest supported card.")
    low_ram = bool(ram is not None and ram < LOW_RAM_GB)

    # Goal shifts the baseline.
    steps = tier["steps"]
    use_turbo = goal == "draft"
    quality_target = tier["quality"]
    max_duration = tier["max_duration"]
    if goal == "draft":
        quality_target = max(QUALITY_LADDER[0], tier["quality"] - 128)
        max_duration = min(max_duration, 5)
    elif goal == "quality":
        steps = steps + 4
        max_duration = max_duration + 2 if tier["offload"] != "full" else max_duration
    if turbo_lora is True:
        use_turbo = True
    elif turbo_lora is False:
        use_turbo = False

    # Reference modes keep extra conditioning in memory.
    if mode in REFERENCE_MODES:
        max_duration = max(2, max_duration - 1)
        notes.append("Reference modes keep images or video in memory, so the clip length was reduced.")

    if low_ram:
        max_duration = max(2, max_duration - 1)
        warnings.append(
            f"System RAM is {ram} GB; offloading is slower here. Close other applications before a long render."
        )

    if use_turbo:
        steps = tier["turbo_steps"]
        notes.append("Draft uses a speed LoRA; apply a 4–8 step H3 turbo LoRA to match these steps.")

    max_duration = _nearest_allowed(max_duration, DURATION_LADDER, "down")
    if duration is None:
        chosen_duration = max_duration
    else:
        try:
            requested = int(duration)
        except (TypeError, ValueError):
            requested = max_duration
        chosen_duration = _nearest_allowed(max(min(requested, max_duration), 2), DURATION_LADDER, "down")
        if requested > max_duration:
            warnings.append(
                f"{requested}s does not fit this GPU in one pass; start with {max_duration}s and continue the clip."
            )

    if quality is None:
        chosen_quality = _nearest_allowed(quality_target, QUALITY_LADDER, "down")
    else:
        try:
            requested_quality = int(quality)
        except (TypeError, ValueError):
            requested_quality = quality_target
        chosen_quality = _nearest_allowed(min(requested_quality, tier["quality"]), QUALITY_LADDER, "down")
        if requested_quality > tier["quality"]:
            warnings.append(
                f"{requested_quality}px exceeds what this GPU holds reliably; using {chosen_quality}px."
            )

    settings = {
        "quality": str(chosen_quality),
        "duration": chosen_duration,
        "steps": steps,
        "sampler": "res_multistep",
        "scheduler": "simple",
        "sage_attention": tier["sage"],
        "fast_preview": goal == "draft",
    }

    notes.append(f"Tier '{tier['name']}' for {vram or 'unknown'} GB of VRAM, goal '{goal}'.")
    if tier["offload"] == "full":
        notes.append("Full offload keeps the render inside VRAM but makes each step slower.")
    elif tier["offload"] == "partial":
        notes.append("Partial offload balances speed and memory; keep other GPU applications closed.")

    return {
        "tier": tier["name"],
        "goal": goal,
        "mode": mode,
        "hardware": hw,
        "settings": settings,
        "limits": {
            "max_duration": max_duration,
            "max_quality": tier["quality"],
            "offload": tier["offload"],
        },
        "use_turbo_lora": use_turbo,
        "warnings": warnings,
        "notes": notes,
    }


def apply_to_body(
    body: dict[str, Any],
    recommendation: dict[str, Any],
    *,
    overwrite: bool = False,
) -> dict[str, Any]:
    """Merge recommended settings into a generator body.

    Only keys the generator understands are written. With ``overwrite``
    disabled an explicit value already present in ``body`` is kept, which is
    the safe default for a form the user has already edited.
    """
    merged = dict(body or {})
    settings = (recommendation or {}).get("settings") or {}
    for key in ("quality", "duration", "steps", "sampler", "scheduler", "sage_attention", "fast_preview"):
        if key not in settings:
            continue
        current = merged.get(key)
        if overwrite or current in (None, "", 0):
            merged[key] = settings[key]
    return merged
