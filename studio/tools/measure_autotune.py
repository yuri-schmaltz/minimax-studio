"""Measure peak VRAM per Auto-Tune setting against a running Studio.

The tiers in ``lib/autotune.py`` are a starting table, not a measurement.
This tool renders a matrix of settings through the Studio HTTP API, samples
the board's VRAM while each render runs, and prints what actually fit on this
machine. Use the result to raise or lower a tier before shipping it.

Nothing is rendered unless ``--run`` is passed:

    python studio/tools/measure_autotune.py                 # show the plan
    python studio/tools/measure_autotune.py --run           # render the matrix
    python studio/tools/measure_autotune.py --run --quick   # fewer renders

It talks to the Studio, not to ComfyUI, so the queue, the prompt builder and
the acceleration settings are the ones a user would really get.
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from lib import autotune  # noqa: E402

DEFAULT_PROMPT = "A slow dolly shot of a lighthouse at dusk, waves breaking on the rocks."
SAMPLE_SECONDS = 0.5
SAFE_HEADROOM = 0.90


# --------------------------------------------------------------------------- #
# plan
# --------------------------------------------------------------------------- #

def build_matrix(qualities, durations, steps_list, mode: str) -> list[dict[str, Any]]:
    """Every combination, in a stable order."""
    return [
        {"quality": str(quality), "duration": int(duration), "steps": int(steps), "mode": mode}
        for quality in qualities
        for duration in durations
        for steps in steps_list
    ]


def quick_matrix(mode: str) -> list[dict[str, Any]]:
    """One axis at a time: the resolution ladder, then the duration ladder."""
    plan = [{"quality": str(q), "duration": 5, "steps": 14, "mode": mode} for q in (480, 608, 736, 768, 1088)]
    plan += [{"quality": "736", "duration": d, "steps": 14, "mode": mode} for d in (4, 6, 8, 10, 15)]
    return plan


# --------------------------------------------------------------------------- #
# Studio and GPU
# --------------------------------------------------------------------------- #

class Studio:
    def __init__(self, base_url: str, token: str = "", timeout: float = 30.0):
        self.base_url = base_url.rstrip("/")
        self.token = token
        self.timeout = timeout

    def request(self, method: str, path: str, body: dict[str, Any] | None = None) -> Any:
        data = json.dumps(body).encode("utf-8") if body is not None else None
        headers = {"Accept": "application/json"}
        if data is not None:
            headers["Content-Type"] = "application/json"
        if self.token:
            headers["Authorization"] = f"Bearer {self.token}"
        request = urllib.request.Request(f"{self.base_url}{path}", data=data, headers=headers, method=method)
        with urllib.request.urlopen(request, timeout=self.timeout) as response:
            raw = response.read().decode("utf-8", errors="replace")
        return json.loads(raw) if raw else {}

    def queue(self, settings: dict[str, Any], prompt: str, seed: int) -> str:
        body = dict(settings)
        body.update(prompt=prompt, seed=seed)
        result = self.request("POST", "/api/generate", body)
        job_id = str(result.get("id") or "")
        if not job_id:
            raise RuntimeError(f"Studio did not return a job id: {result}")
        return job_id

    def job(self, job_id: str) -> dict[str, Any]:
        return self.request("GET", f"/api/jobs/{job_id}")

    def busy(self) -> bool:
        jobs = (self.request("GET", "/api/jobs") or {}).get("jobs") or []
        return any(job.get("status") in ("queued", "running") for job in jobs)


def vram_sample() -> tuple[float | None, float | None]:
    """(used, total) in GB from nvidia-smi, or (None, None)."""
    binary = shutil.which("nvidia-smi")
    if not binary:
        return None, None
    try:
        result = subprocess.run(
            [binary, "--query-gpu=memory.used,memory.total", "--format=csv,noheader,nounits"],
            capture_output=True, text=True, timeout=5,
        )
    except (OSError, subprocess.SubprocessError):
        return None, None
    line = next((row.strip() for row in (result.stdout or "").splitlines() if row.strip()), "")
    parts = [part.strip() for part in line.split(",")]
    if len(parts) < 2:
        return None, None
    try:
        return float(parts[0]) / 1024.0, float(parts[1]) / 1024.0
    except ValueError:
        return None, None


def watch_job(studio: Studio, job_id: str, timeout: float) -> dict[str, Any]:
    """Wait for one job while sampling VRAM; return the measurement."""
    peak = 0.0
    total = None
    started = time.monotonic()
    status = "unknown"
    error = None
    while time.monotonic() - started < timeout:
        used, board_total = vram_sample()
        if used is not None:
            peak = max(peak, used)
        if board_total:
            total = board_total
        try:
            job = studio.job(job_id)
        except (urllib.error.URLError, OSError, json.JSONDecodeError) as exc:
            error = str(exc)
            break
        status = str(job.get("status") or "unknown")
        if status in ("done", "error", "cancelled"):
            error = job.get("error") or error
            break
        time.sleep(SAMPLE_SECONDS)
    else:
        status = "timeout"
    return {
        "status": status,
        "error": error,
        "peak_vram_gb": round(peak, 2),
        "vram_total_gb": round(total, 2) if total else None,
        "seconds": round(time.monotonic() - started, 1),
    }


# --------------------------------------------------------------------------- #
# report
# --------------------------------------------------------------------------- #

def summarize(rows: list[dict[str, Any]]) -> dict[str, Any]:
    """What fit, per quality: the longest duration that stayed inside the headroom."""
    fits: dict[str, dict[str, Any]] = {}
    for row in rows:
        quality = str(row.get("quality"))
        entry = fits.setdefault(quality, {"fits": [], "failed": []})
        total = row.get("vram_total_gb")
        peak = row.get("peak_vram_gb")
        inside = (
            row.get("status") == "done"
            and peak is not None
            and (not total or peak <= total * SAFE_HEADROOM)
        )
        (entry["fits"] if inside else entry["failed"]).append(row)
    out = {}
    for quality, entry in fits.items():
        durations = [int(row["duration"]) for row in entry["fits"]]
        out[quality] = {
            "max_duration_that_fit": max(durations) if durations else 0,
            "measured": len(entry["fits"]) + len(entry["failed"]),
            "failures": [
                {"duration": row["duration"], "steps": row["steps"], "status": row["status"], "peak_vram_gb": row["peak_vram_gb"]}
                for row in entry["failed"]
            ],
        }
    return out


def compare_with_policy(rows: list[dict[str, Any]], hardware: dict[str, Any]) -> list[str]:
    """Lines describing where the current recommendation would have been wrong."""
    notes: list[str] = []
    for row in rows:
        if row.get("status") != "done":
            continue
        recommendation = autotune.recommend(
            hardware,
            mode=row.get("mode", "t2v"),
            goal=row.get("goal", "balanced"),
            duration=row.get("duration"),
            quality=row.get("quality"),
        )
        settings = recommendation["settings"]
        if str(settings["quality"]) == str(row["quality"]) and int(settings["duration"]) == int(row["duration"]):
            total = row.get("vram_total_gb")
            peak = row.get("peak_vram_gb")
            if total and peak and peak > total * SAFE_HEADROOM:
                notes.append(
                    f"tier '{recommendation['tier']}' recommends {row['quality']}p/{row['duration']}s "
                    f"but it peaked at {peak} GB of {total} GB"
                )
    return notes


def print_table(rows: list[dict[str, Any]]) -> None:
    header = f"{'quality':>8} {'dur':>4} {'steps':>6} {'status':>9} {'peak GB':>8} {'total GB':>9} {'sec':>7}"
    print(header)
    print("-" * len(header))
    for row in rows:
        print(
            f"{row.get('quality', ''):>8} {row.get('duration', ''):>4} {row.get('steps', ''):>6} "
            f"{row.get('status', ''):>9} {row.get('peak_vram_gb', ''):>8} {row.get('vram_total_gb', ''):>9} {row.get('seconds', ''):>7}"
        )


# --------------------------------------------------------------------------- #
# entry point
# --------------------------------------------------------------------------- #

def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--studio-url", default=os.environ.get("H3_STUDIO_URL", "http://127.0.0.1:8787"))
    parser.add_argument("--token", default=os.environ.get("H3_STUDIO_TOKEN", ""))
    parser.add_argument("--prompt", default=DEFAULT_PROMPT)
    parser.add_argument("--mode", default="t2v", choices=["t2v", "ref", "face", "v2v"])
    parser.add_argument("--qualities", default="480,608,736,768,1088")
    parser.add_argument("--durations", default="4,6,10")
    parser.add_argument("--steps", default="6,14,20")
    parser.add_argument("--goal", default="balanced", choices=list(autotune.GOALS))
    parser.add_argument("--timeout", type=float, default=1800.0, help="seconds per render")
    parser.add_argument("--out", default="", help="write the measurements as JSON to this path")
    parser.add_argument("--quick", action="store_true", help="measure one axis at a time")
    parser.add_argument("--run", action="store_true", help="actually render; without it only the plan is printed")
    parser.add_argument("--force", action="store_true", help="render even when the queue is busy")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    if args.quick:
        plan = quick_matrix(args.mode)
    else:
        plan = build_matrix(
            [q.strip() for q in args.qualities.split(",") if q.strip()],
            [d.strip() for d in args.durations.split(",") if d.strip()],
            [s.strip() for s in args.steps.split(",") if s.strip()],
            args.mode,
        )
    hardware = autotune.detect_hardware()

    print(f"Studio: {args.studio_url}")
    print(f"GPU: {hardware.get('gpu_name') or 'not detected'} · VRAM {hardware.get('vram_total_gb')} GB · RAM {hardware.get('ram_total_gb')} GB")
    print(f"Plan: {len(plan)} renders")
    print_table([{**row, "status": "planned"} for row in plan])
    if not args.run:
        print("\nNothing was rendered. Pass --run to measure.")
        return 0

    studio = Studio(args.studio_url, args.token)
    try:
        if studio.busy() and not args.force:
            print("\nThe Studio queue is busy; wait for it to empty or pass --force.", file=sys.stderr)
            return 2
    except (urllib.error.URLError, OSError) as exc:
        print(f"\nCould not reach the Studio at {args.studio_url}: {exc}", file=sys.stderr)
        return 2

    rows: list[dict[str, Any]] = []
    for index, settings in enumerate(plan, start=1):
        print(f"\n[{index}/{len(plan)}] {settings}")
        row = dict(settings)
        row["goal"] = args.goal
        try:
            job_id = studio.queue(settings, args.prompt, seed=1000 + index)
        except (urllib.error.URLError, OSError, RuntimeError, json.JSONDecodeError) as exc:
            row.update(status="queue-error", error=str(exc), peak_vram_gb=None, vram_total_gb=None, seconds=0)
            rows.append(row)
            print(f"  could not queue: {exc}")
            continue
        row.update(watch_job(studio, job_id, args.timeout))
        rows.append(row)
        print(f"  {row['status']} · peak {row['peak_vram_gb']} GB of {row['vram_total_gb']} GB · {row['seconds']}s")

    print("\nMeasurements")
    print_table(rows)
    summary = summarize(rows)
    print("\nWhat fit on this machine")
    print(json.dumps(summary, indent=2, ensure_ascii=False))
    notes = compare_with_policy(rows, hardware)
    if notes:
        print("\nWhere the current tiers disagree with the measurements")
        for note in notes:
            print(f"- {note}")
    else:
        print("\nThe current tiers agree with every measurement taken.")

    if args.out:
        payload = {"hardware": hardware, "plan": plan, "rows": rows, "summary": summary, "policy_notes": notes}
        Path(args.out).write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")
        print(f"\nWrote {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
