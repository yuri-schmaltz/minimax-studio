import tempfile
import unittest
from pathlib import Path
from lib.projects import ProjectStore


class ProjectTakeTests(unittest.TestCase):
    def test_takes_are_versioned_and_kept_after_updates(self):
        with tempfile.TemporaryDirectory() as directory:
            store = ProjectStore(Path(directory)); store.migrate()
            project = store.create("Filme")
            scene = store.add_scene(project["id"], title="Cena 1")
            first = store.create_take(project["id"], scene["id"], prompt="Plano aberto")
            second = store.create_take(project["id"], scene["id"], prompt="Plano fechado")
            store.update_take(project["id"], first["id"], status="done", output_path="clips/first.mp4")
            store.sync_take_job(project["id"], second["id"], status="running", job_id="job-2")
            takes = store.takes(project["id"], scene["id"])
            self.assertEqual([take["version"] for take in takes], [2, 1])
            self.assertEqual(takes[1]["status"], "done")
            self.assertEqual(second["version"], 2)
            self.assertEqual(takes[0]["status"], "running")
