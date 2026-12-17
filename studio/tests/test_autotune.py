"""Auto-Tune policy: tiers, clamping, request handling and the HTTP surface."""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from fastapi import FastAPI
from fastapi.testclient import TestClient

from lib import autotune
from lib.autotune_api import create_router


def _hw(vram: float | None, ram: float | None = 64.0) -> dict:
    return {
        "gpu_name": "Test GPU" if vram else None,
        "vram_total_gb": vram,
        "vram_free_gb": vram,
        "driver": "580.00",
        "compute_cap": "8.9",
        "ram_total_gb": ram,
        "cpu_threads": 16,
    }


class TierSelection(unittest.TestCase):
    def test_tiers_grow_with_vram(self):
        names = [autotune.pick_tier(v)["name"] for v in (6, 12, 16, 24, 48)]
        self.assertEqual(names, ["entry", "compact", "mainstream", "performance", "workstation"])

    def test_unknown_vram_falls_back_to_safest_tier(self):
        for value in (None, 0, -4, float("nan")):
            self.assertEqual(autotune.pick_tier(value)["name"], "entry")

    def test_never_recommends_a_quality_above_the_tier(self):
        for vram in (6, 12, 16, 24, 48):
            tier = autotune.pick_tier(vram)
            rec = autotune.recommend(_hw(vram), quality=1088)
            self.assertLessEqual(int(rec["settings"]["quality"]), tier["quality"])
            if 1088 > tier["quality"]:
                self.assertTrue(any("exceeds" in w for w in rec["warnings"]))
            else:
                self.assertEqual(rec["warnings"], [])


class Recommendation(unittest.TestCase):
    def test_duration_is_clamped_and_kept_on_the_ladder(self):
        rec = autotune.recommend(_hw(12), duration=15)
        self.assertIn(rec["settings"]["duration"], autotune.DURATION_LADDER)
        self.assertLessEqual(rec["settings"]["duration"], rec["limits"]["max_duration"])
        self.assertTrue(any("does not fit" in w for w in rec["warnings"]))

    def test_requested_duration_inside_the_limit_is_kept(self):
        rec = autotune.recommend(_hw(24), duration=6)
        self.assertEqual(rec["settings"]["duration"], 6)
        self.assertEqual(rec["warnings"], [])

    def test_draft_is_cheaper_than_quality(self):
        draft = autotune.recommend(_hw(24), goal="draft")
        quality = autotune.recommend(_hw(24), goal="quality")
        self.assertLess(draft["settings"]["steps"], quality["settings"]["steps"])
        self.assertLessEqual(int(draft["settings"]["quality"]), int(quality["settings"]["quality"]))
        self.assertTrue(draft["settings"]["fast_preview"])
        self.assertFalse(quality["settings"]["fast_preview"])

    def test_reference_modes_shrink_the_clip(self):
        plain = autotune.recommend(_hw(24), mode="t2v")
        ref = autotune.recommend(_hw(24), mode="ref")
        self.assertLessEqual(ref["settings"]["duration"], plain["settings"]["duration"])
        self.assertTrue(any("Reference modes" in n for n in ref["notes"]))

    def test_low_ram_warns_and_shortens(self):
        full = autotune.recommend(_hw(24, ram=64))
        low = autotune.recommend(_hw(24, ram=16))
        self.assertLessEqual(low["settings"]["duration"], full["settings"]["duration"])
        self.assertTrue(any("System RAM" in w for w in low["warnings"]))

    def test_unknown_goal_and_mode_are_normalized(self):
        rec = autotune.recommend(_hw(24), goal="ultra", mode="nonsense")
        self.assertEqual(rec["goal"], "balanced")
        self.assertEqual(rec["mode"], "t2v")

    def test_turbo_lora_can_be_forced_off(self):
        rec = autotune.recommend(_hw(24), goal="draft", turbo_lora=False)
        self.assertFalse(rec["use_turbo_lora"])
        self.assertEqual(rec["settings"]["steps"], autotune.pick_tier(24)["steps"])

    def test_recommendation_is_deterministic(self):
        first = autotune.recommend(_hw(16), goal="quality", mode="ref")
        second = autotune.recommend(_hw(16), goal="quality", mode="ref")
        self.assertEqual(first, second)

    def test_settings_match_generator_fields(self):
        allowed = {
            "quality": str,
            "duration": int,
            "steps": int,
            "sampler": str,
            "scheduler": str,
            "sage_attention": str,
            "fast_preview": bool,
        }
        rec = autotune.recommend(_hw(16))
        self.assertEqual(set(rec["settings"]), set(allowed))
        for key, kind in allowed.items():
            self.assertIsInstance(rec["settings"][key], kind)


class ApplyToBody(unittest.TestCase):
    def test_fills_empty_fields_only(self):
        rec = autotune.recommend(_hw(24))
        body = {"prompt": "a cat", "duration": 3, "steps": None}
        merged = autotune.apply_to_body(body, rec)
        self.assertEqual(merged["duration"], 3)
        self.assertEqual(merged["steps"], rec["settings"]["steps"])
        self.assertEqual(merged["prompt"], "a cat")

    def test_overwrite_replaces_existing_values(self):
        rec = autotune.recommend(_hw(24))
        merged = autotune.apply_to_body({"duration": 3}, rec, overwrite=True)
        self.assertEqual(merged["duration"], rec["settings"]["duration"])

    def test_unknown_keys_are_not_written(self):
        rec = autotune.recommend(_hw(24))
        rec["settings"]["nonsense"] = 1
        merged = autotune.apply_to_body({}, rec)
        self.assertNotIn("nonsense", merged)


class Router(unittest.TestCase):
    def setUp(self):
        app = FastAPI()
        app.include_router(create_router(lambda: _hw(16)))
        self.client = TestClient(app)

    def test_profile_returns_a_recommendation(self):
        response = self.client.get("/api/autotune/profile?goal=quality&mode=ref")
        self.assertEqual(response.status_code, 200)
        payload = response.json()
        self.assertEqual(payload["goal"], "quality")
        self.assertEqual(payload["mode"], "ref")
        self.assertEqual(payload["hardware"]["vram_total_gb"], 16)

    def test_recommend_accepts_a_request(self):
        response = self.client.post("/api/autotune/recommend", json={"goal": "draft", "duration": 15})
        self.assertEqual(response.status_code, 200)
        self.assertIn(response.json()["settings"]["duration"], autotune.DURATION_LADDER)

    def test_recommend_uses_supplied_hardware(self):
        response = self.client.post("/api/autotune/recommend", json={"hardware": _hw(48)})
        self.assertEqual(response.json()["tier"], "workstation")

    def test_recommend_rejects_a_non_object_body(self):
        response = self.client.post("/api/autotune/recommend", json=["nope"])
        self.assertIn(response.status_code, (400, 422))


if __name__ == "__main__":
    unittest.main()
