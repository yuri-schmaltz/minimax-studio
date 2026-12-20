import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from fastapi import FastAPI
from fastapi.testclient import TestClient

from lib.projects import ProjectStore
from lib.projects_api import create_router


class ProjectsApiTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.store = ProjectStore(Path(self.tmp.name))
        self.store.migrate()
        app = FastAPI()
        app.include_router(create_router(self.store))
        self.client = TestClient(app)

    def tearDown(self):
        self.tmp.cleanup()

    def test_create_scene_take_and_patch(self):
        project = self.client.post("/api/projects", json={"name": "Filme"}).json()
        scene = self.client.post(
            f"/api/projects/{project['id']}/scenes",
            json={"title": "Cena 1", "prompt": "Abertura"},
        ).json()
        take = self.client.post(
            f"/api/projects/{project['id']}/scenes/{scene['id']}/takes",
            json={"prompt": "take 1"},
        ).json()
        self.assertEqual(take["version"], 1)
        listed = self.client.get(
            f"/api/projects/{project['id']}/scenes/{scene['id']}/takes"
        ).json()["takes"]
        self.assertEqual(listed[0]["id"], take["id"])
        patched = self.client.patch(
            f"/api/projects/{project['id']}/takes/{take['id']}",
            json={"status": "done", "job_id": "j1", "output_path": "clips/a.mp4"},
        ).json()
        self.assertEqual(patched["status"], "done")
        self.assertEqual(patched["job_id"], "j1")
        self.assertEqual(patched["output_path"], "clips/a.mp4")

    def test_scene_project_mismatch_returns_404(self):
        p1 = self.client.post("/api/projects", json={"name": "P1"}).json()
        p2 = self.client.post("/api/projects", json={"name": "P2"}).json()
        scene = self.client.post(f"/api/projects/{p1['id']}/scenes", json={"title": "Cena"}).json()
        response = self.client.post(
            f"/api/projects/{p2['id']}/scenes/{scene['id']}/takes",
            json={"prompt": "x"},
        )
        self.assertEqual(response.status_code, 404)


if __name__ == "__main__":
    unittest.main()
