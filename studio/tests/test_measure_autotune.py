"""The Auto-Tune measurement tool: plan, summary and policy comparison."""
from __future__ import annotations

import importlib.util
import io
import sys
import unittest
from contextlib import redirect_stdout
from pathlib import Path

STUDIO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(STUDIO))

spec = importlib.util.spec_from_file_location("measure_autotune", STUDIO / "tools" / "measure_autotune.py")
measure = importlib.util.module_from_spec(spec)
spec.loader.exec_module(measure)

from lib import autotune  # noqa: E402


def row(quality, duration, *, status="done", peak=6.0, total=12.0, steps=14, mode="t2v", goal="balanced"):
    return {
        "quality": str(quality),
        "duration": duration,
        "steps": steps,
        "mode": mode,
        "goal": goal,
        "status": status,
        "error": None,
        "peak_vram_gb": peak,
        "vram_total_gb": total,
        "seconds": 30.0,
    }


class Plan(unittest.TestCase):
    def test_matrix_covers_every_combination_in_a_stable_order(self):
        plan = measure.build_matrix([480, 736], [4, 6], [6, 20], "t2v")
        self.assertEqual(len(plan), 8)
        self.assertEqual(plan[0], {"quality": "480", "duration": 4, "steps": 6, "mode": "t2v"})
        self.assertEqual(plan[-1], {"quality": "736", "duration": 6, "steps": 20, "mode": "t2v"})

    def test_quick_plan_walks_one_axis_at_a_time(self):
        plan = measure.quick_matrix("t2v")
        self.assertEqual(len(plan), 10)
        self.assertIn("1088", [entry["quality"] for entry in plan])
        self.assertEqual({entry["steps"] for entry in plan}, {14})

    def test_dry_run_prints_the_plan_and_renders_nothing(self):
        buffer = io.StringIO()
        with redirect_stdout(buffer):
            code = measure.main(["--quick"])
        self.assertEqual(code, 0)
        output = buffer.getvalue()
        self.assertIn("Nothing was rendered", output)
        self.assertIn("planned", output)


class Summary(unittest.TestCase):
    def test_longest_duration_inside_the_headroom_is_reported(self):
        rows = [row(736, 4, peak=8.0), row(736, 6, peak=9.5), row(736, 10, peak=11.8)]
        summary = measure.summarize(rows)
        self.assertEqual(summary["736"]["max_duration_that_fit"], 6)
        self.assertEqual(summary["736"]["measured"], 3)
        self.assertEqual(summary["736"]["failures"][0]["duration"], 10)

    def test_a_failed_render_never_counts_as_fitting(self):
        rows = [row(1088, 4, status="error", peak=11.9)]
        summary = measure.summarize(rows)
        self.assertEqual(summary["1088"]["max_duration_that_fit"], 0)
        self.assertEqual(summary["1088"]["failures"][0]["status"], "error")

    def test_a_render_that_touched_the_whole_board_is_a_failure(self):
        rows = [row(736, 4, peak=12.0, total=12.0)]
        summary = measure.summarize(rows)
        self.assertEqual(summary["736"]["max_duration_that_fit"], 0)


class Policy(unittest.TestCase):
    def setUp(self):
        self.hardware = {"gpu_name": "Test GPU", "vram_total_gb": 12.0, "ram_total_gb": 64.0}

    def test_a_recommended_setting_that_overflows_the_board_is_flagged(self):
        recommendation = autotune.recommend(self.hardware, goal="balanced")
        settings = recommendation["settings"]
        rows = [row(settings["quality"], settings["duration"], peak=11.9, total=12.0)]
        notes = measure.compare_with_policy(rows, self.hardware)
        self.assertTrue(notes)
        self.assertIn(recommendation["tier"], notes[0])

    def test_a_recommended_setting_that_fits_is_not_flagged(self):
        recommendation = autotune.recommend(self.hardware, goal="balanced")
        settings = recommendation["settings"]
        rows = [row(settings["quality"], settings["duration"], peak=7.0, total=12.0)]
        self.assertEqual(measure.compare_with_policy(rows, self.hardware), [])

    def test_rows_the_policy_would_not_have_recommended_are_ignored(self):
        rows = [row("1088", 15, peak=11.9, total=12.0)]
        self.assertEqual(measure.compare_with_policy(rows, self.hardware), [])

    def test_failed_rows_are_ignored(self):
        recommendation = autotune.recommend(self.hardware, goal="balanced")
        settings = recommendation["settings"]
        rows = [row(settings["quality"], settings["duration"], status="error", peak=11.9, total=12.0)]
        self.assertEqual(measure.compare_with_policy(rows, self.hardware), [])


if __name__ == "__main__":
    unittest.main()
