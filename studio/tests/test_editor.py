"""Timeline editor: project model, path safety, HTTP surface and a real export."""
from __future__ import annotations

import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from fastapi import FastAPI
from fastapi.testclient import TestClient

from lib import editor
from lib.editor_api import create_router

FFMPEG = shutil.which("ffmpeg")
JOB_A = "11111111-2222-3333-4444-555555555555"
JOB_B = "66666666-7777-8888-9999-aaaaaaaaaaaa"


def make_video(path: Path, seconds: float, *, audio: bool = True, size: str = "320x240") -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    command = [FFMPEG, "-v", "error", "-y", "-f", "lavfi", "-i", f"testsrc=size={size}:rate=24:duration={seconds}"]
    if audio:
        command += ["-f", "lavfi", "-i", f"sine=frequency=440:duration={seconds}"]
    command += ["-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p"]
    if audio:
        command += ["-c:a", "aac", "-shortest"]
    command.append(str(path))
    subprocess.run(command, check=True, capture_output=True)


class EditorTestCase(unittest.TestCase):
    def setUp(self):
        if not FFMPEG:
            self.skipTest("ffmpeg is required to build the test media")
        self.tmp = tempfile.TemporaryDirectory()
        self.data = Path(self.tmp.name) / "data"
        (self.data / "clips").mkdir(parents=True)
        (self.data / "gallery").mkdir(parents=True)
        self.addCleanup(self.tmp.cleanup)

    def video(self, name: str, seconds: float = 2.0, **kwargs) -> Path:
        path = self.data / "clips" / name
        make_video(path, seconds, **kwargs)
        return path


class Model(EditorTestCase):
    def test_new_project_defaults(self):
        project = editor.new_project("My film")
        self.assertEqual(project["name"], "My film")
        self.assertEqual(project["aspect"], "16:9")
        self.assertEqual(project["clips"], [])
        self.assertEqual(editor.canvas_size(project), (1308, 736))

    def test_new_project_rejects_unknown_aspect_and_quality(self):
        with self.assertRaises(editor.EditorError):
            editor.new_project("x", "5:4")
        with self.assertRaises(editor.EditorError):
            editor.new_project("x", "16:9", 999)
        with self.assertRaises(editor.EditorError):
            editor.new_project("   ")

    def test_canvas_follows_aspect(self):
        self.assertEqual(editor.canvas_size({"aspect": "9:16", "quality": 736}), (736, 1308))
        self.assertEqual(editor.canvas_size({"aspect": "1:1", "quality": 480}), (480, 480))

    def test_add_clip_probes_the_file(self):
        self.video(f"{JOB_A}.mp4", 2.0)
        project = editor.new_project()
        clip = editor.add_clip(self.data, project, job_id=JOB_A)
        self.assertEqual(clip["in"], 0.0)
        self.assertAlmostEqual(clip["out"], 2.0, places=1)
        self.assertTrue(clip["has_audio"])
        self.assertEqual(len(project["clips"]), 1)

    def test_add_clip_rejects_a_file_outside_media_folders(self):
        outside = Path(self.tmp.name) / "secret.mp4"
        make_video(outside, 1.0)
        with self.assertRaises(editor.EditorError) as ctx:
            editor.add_clip(self.data, editor.new_project(), local_path=str(outside))
        self.assertIn("outside", str(ctx.exception))

    def test_add_clip_rejects_an_unknown_job_id(self):
        with self.assertRaises(editor.EditorError):
            editor.add_clip(self.data, editor.new_project(), job_id="../../etc/passwd")

    def test_add_clip_rejects_audio_only_media(self):
        path = self.data / "clips" / f"{JOB_A}.mp4"
        subprocess.run([FFMPEG, "-v", "error", "-y", "-f", "lavfi", "-i", "sine=frequency=440:duration=2",
                        str(path)], check=True, capture_output=True)
        with self.assertRaises(editor.EditorError) as ctx:
            editor.add_clip(self.data, editor.new_project(), job_id=JOB_A)
        self.assertIn("no video stream", str(ctx.exception))

    def test_trim_validation(self):
        self.video(f"{JOB_A}.mp4", 3.0)
        project = editor.new_project()
        clip = editor.add_clip(self.data, project, job_id=JOB_A)
        editor.update_clip(project, clip["id"], {"in": 1.0, "out": 2.0})
        self.assertEqual((clip["in"], clip["out"]), (1.0, 2.0))
        for bad in ({"in": -1}, {"out": 99}, {"in": 2.5, "out": 2.6}, {"volume": 5}, {"volume": "loud"}):
            with self.assertRaises(editor.EditorError):
                editor.update_clip(project, clip["id"], bad)

    def test_reorder_and_remove(self):
        self.video(f"{JOB_A}.mp4", 1.0)
        self.video(f"{JOB_B}.mp4", 1.0)
        project = editor.new_project()
        first = editor.add_clip(self.data, project, job_id=JOB_A)
        second = editor.add_clip(self.data, project, job_id=JOB_B)
        editor.move_clip(project, second["id"], 0)
        self.assertEqual([c["id"] for c in project["clips"]], [second["id"], first["id"]])
        with self.assertRaises(editor.EditorError):
            editor.move_clip(project, first["id"], 7)
        editor.remove_clip(project, first["id"])
        self.assertEqual(len(project["clips"]), 1)
        with self.assertRaises(editor.EditorError):
            editor.remove_clip(project, first["id"])

    def test_timeline_duration_covers_every_track(self):
        self.video(f"{JOB_A}.mp4", 2.0)
        project = editor.new_project()
        editor.add_clip(self.data, project, job_id=JOB_A)
        editor.add_title(project, "Hello", start=1.0, duration=5.0)
        self.assertAlmostEqual(editor.timeline_duration(project), 6.0, places=1)

    def test_titles_are_validated(self):
        project = editor.new_project()
        title = editor.add_title(project, "Hello", start=0, duration=2)
        self.assertEqual(title["text"], "Hello")
        for bad in ({"text": "  "}, {"start": -1}, {"duration": 0.05}, {"size": "big"}):
            with self.assertRaises(editor.EditorError):
                editor.update_title(project, title["id"], bad)

    def test_persistence_round_trip(self):
        self.video(f"{JOB_A}.mp4", 1.0)
        project = editor.new_project("Saved")
        editor.add_clip(self.data, project, job_id=JOB_A)
        editor.save(self.data, project)
        loaded = editor.load(self.data, project["id"])
        self.assertEqual(loaded["name"], "Saved")
        self.assertEqual(len(loaded["clips"]), 1)
        summary = editor.list_projects(self.data)
        self.assertEqual(len(summary), 1)
        self.assertEqual(summary[0]["clip_count"], 1)
        editor.delete(self.data, project["id"])
        with self.assertRaises(editor.EditorError):
            editor.load(self.data, project["id"])

    def test_load_rejects_a_bad_id(self):
        for bad in ("../x", "abc", ""):
            with self.assertRaises(editor.EditorError):
                editor.load(self.data, bad)


class Export(EditorTestCase):
    @unittest.skipUnless(FFMPEG, "ffmpeg is required for export tests")
    def test_export_concatenates_trimmed_clips(self):
        self.video(f"{JOB_A}.mp4", 2.0)
        self.video(f"{JOB_B}.mp4", 2.0, audio=False)
        project = editor.new_project("Cut", "16:9", 352)
        first = editor.add_clip(self.data, project, job_id=JOB_A)
        editor.add_clip(self.data, project, job_id=JOB_B)
        editor.update_clip(project, first["id"], {"in": 0.5, "out": 1.5})
        result = editor.export_media(self.data, project)
        path = Path(result["path"])
        self.assertTrue(path.is_file())
        info = editor.probe(path)
        self.assertTrue(info["has_video"])
        self.assertTrue(info["has_audio"])
        self.assertAlmostEqual(info["duration"], 3.0, delta=0.35)
        self.assertEqual((info["width"], info["height"]), editor.canvas_size(project))

    @unittest.skipUnless(FFMPEG, "ffmpeg is required for export tests")
    def test_export_mixes_the_audio_track(self):
        self.video(f"{JOB_A}.mp4", 2.0)
        song = self.data / "clips" / "song.mp3"
        subprocess.run([FFMPEG, "-v", "error", "-y", "-f", "lavfi", "-i", "sine=frequency=220:duration=2",
                        str(song)], check=True, capture_output=True)
        project = editor.new_project("Mix", "16:9", 352)
        editor.add_clip(self.data, project, job_id=JOB_A)
        editor.add_audio(self.data, project, local_path=str(song), start=0.5)
        result = editor.export_media(self.data, project)
        info = editor.probe(Path(result["path"]))
        self.assertTrue(info["has_audio"])
        self.assertAlmostEqual(info["duration"], 2.5, delta=0.35)

    @unittest.skipUnless(FFMPEG, "ffmpeg is required for export tests")
    def test_export_renders_a_title(self):
        self.video(f"{JOB_A}.mp4", 2.0)
        project = editor.new_project("Titled", "16:9", 352)
        editor.add_clip(self.data, project, job_id=JOB_A)
        editor.add_title(project, "Hello: world", start=0.2, duration=1.0)
        result = editor.export_media(self.data, project)
        self.assertTrue(Path(result["path"]).is_file())
        if editor.has_drawtext() and editor._find_font():
            self.assertEqual(result["warnings"], [])
        else:
            self.assertTrue(any("Titles were not rendered" in w for w in result["warnings"]))

    def test_export_refuses_an_empty_timeline(self):
        with self.assertRaises(editor.EditorError) as ctx:
            editor.export_media(self.data, editor.new_project())
        self.assertIn("at least one video clip", str(ctx.exception))

    def test_export_refuses_a_missing_file(self):
        project = editor.new_project()
        project["clips"].append({"id": "x", "source": str(self.data / "clips" / "gone.mp4"),
                                 "label": "gone", "in": 0, "out": 1, "source_duration": 1})
        with self.assertRaises(editor.EditorError) as ctx:
            editor.export_media(self.data, project)
        self.assertIn("missing its file", str(ctx.exception))


class Router(EditorTestCase):
    def setUp(self):
        super().setUp()
        app = FastAPI()
        app.include_router(create_router(self.data, gallery=lambda: [
            {"id": JOB_A, "prompt": "a cat", "done_at": 2},
            {"id": JOB_B, "prompt": "a dog", "done_at": 1},
        ]))
        self.client = TestClient(app)

    def create(self, **body):
        response = self.client.post("/api/editor/projects", json=body)
        self.assertEqual(response.status_code, 200)
        return response.json()

    def test_project_lifecycle(self):
        project = self.create(name="Film", aspect="9:16", quality=480)
        self.assertEqual(project["aspect"], "9:16")
        listed = self.client.get("/api/editor/projects").json()["projects"]
        self.assertEqual(listed[0]["id"], project["id"])
        patched = self.client.patch(f"/api/editor/projects/{project['id']}", json={"name": "Renamed"})
        self.assertEqual(patched.json()["name"], "Renamed")
        self.assertEqual(self.client.delete(f"/api/editor/projects/{project['id']}").status_code, 200)
        self.assertEqual(self.client.get(f"/api/editor/projects/{project['id']}").status_code, 404)

    def test_rejects_an_invalid_project_id(self):
        self.assertEqual(self.client.get("/api/editor/projects/not-a-project").status_code, 400)
        self.assertIn(self.client.get("/api/editor/projects/..%2Fetc").status_code, (400, 404))

    def test_clip_routes(self):
        self.video(f"{JOB_A}.mp4", 2.0)
        project = self.create(name="Film")
        added = self.client.post(f"/api/editor/projects/{project['id']}/clips", json={"job_id": JOB_A})
        self.assertEqual(added.status_code, 200)
        clip_id = added.json()["clip"]["id"]
        trimmed = self.client.patch(
            f"/api/editor/projects/{project['id']}/clips/{clip_id}", json={"in": 0.2, "out": 1.2, "volume": 0.5}
        )
        self.assertEqual(trimmed.json()["clip"]["out"], 1.2)
        bad = self.client.patch(f"/api/editor/projects/{project['id']}/clips/{clip_id}", json={"out": 99})
        self.assertEqual(bad.status_code, 400)
        missing = self.client.patch(f"/api/editor/projects/{project['id']}/clips/nope", json={"out": 1})
        self.assertEqual(missing.status_code, 404)
        self.assertEqual(
            self.client.delete(f"/api/editor/projects/{project['id']}/clips/{clip_id}").status_code, 200
        )

    def test_title_and_media_routes(self):
        project = self.create(name="Film")
        added = self.client.post(f"/api/editor/projects/{project['id']}/titles", json={"text": "Hi", "duration": 2})
        self.assertEqual(added.status_code, 200)
        title_id = added.json()["title"]["id"]
        self.assertEqual(
            self.client.patch(f"/api/editor/projects/{project['id']}/titles/{title_id}", json={"text": "Bye"}).json()["title"]["text"],
            "Bye",
        )
        self.assertEqual(
            self.client.post(f"/api/editor/projects/{project['id']}/titles", json={"text": ""}).status_code, 400
        )
        media = self.client.get("/api/editor/media").json()
        self.assertEqual(media["count"], 2)
        self.assertEqual(media["items"][0]["id"], JOB_A)

    def test_export_route_and_download(self):
        if not FFMPEG:
            self.skipTest("ffmpeg is required")
        self.video(f"{JOB_A}.mp4", 1.0, size="352x198")
        project = self.create(name="Film", quality=352)
        self.client.post(f"/api/editor/projects/{project['id']}/clips", json={"job_id": JOB_A})
        exported = self.client.post(f"/api/editor/projects/{project['id']}/export")
        self.assertEqual(exported.status_code, 200, exported.text)
        key = exported.json()["id"]
        download = self.client.get(f"/api/editor/exports/{key}")
        self.assertEqual(download.status_code, 200)
        self.assertEqual(download.headers["content-type"], "video/mp4")
        self.assertEqual(self.client.get("/api/editor/exports/not-a-key").status_code, 400)
        self.assertEqual(self.client.get(f"/api/editor/exports/{'0' * 32}").status_code, 404)

    def test_export_route_reports_an_empty_timeline(self):
        project = self.create(name="Film")
        response = self.client.post(f"/api/editor/projects/{project['id']}/export")
        self.assertEqual(response.status_code, 400)
        self.assertIn("at least one video clip", response.json()["detail"])

    def test_projects_are_stored_as_json_on_disk(self):
        project = self.create(name="On disk")
        path = self.data / "editor" / f"{project['id']}.json"
        self.assertTrue(path.is_file())
        self.assertEqual(json.loads(path.read_text(encoding="utf-8"))["name"], "On disk")


if __name__ == "__main__":
    unittest.main()
