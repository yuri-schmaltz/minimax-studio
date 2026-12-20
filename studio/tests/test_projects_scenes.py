import tempfile
import unittest
from pathlib import Path
from lib.projects import ProjectStore


class ProjectSceneTests(unittest.TestCase):
    def test_assets_and_scenes_are_scoped_and_ordered(self):
        with tempfile.TemporaryDirectory() as directory:
            store = ProjectStore(Path(directory)); store.migrate()
            project = store.create("Filme")
            store.add_asset(project["id"], kind="reference", logical_path="refs/hero.png", sha256="abc")
            first = store.add_scene(project["id"], title="Abertura", prompt="Nascer do sol")
            second = store.add_scene(project["id"], title="Caminhada")
            self.assertEqual([s["id"] for s in store.scenes(project["id"])], [first["id"], second["id"]])
            self.assertEqual(store.get(project["id"])["assets"][0]["logical_path"], "refs/hero.png")
