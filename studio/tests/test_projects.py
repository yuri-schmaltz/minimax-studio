import tempfile
import unittest
from pathlib import Path

from lib.projects import ProjectNotFound, ProjectStore


class ProjectStoreTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.store = ProjectStore(Path(self.tmp.name))
        self.store.migrate()

    def tearDown(self):
        self.tmp.cleanup()

    def test_create_persists_settings_and_lists_newest_first(self):
        first = self.store.create("Primeiro", settings={"aspect": "16:9"})
        second = self.store.create("Segundo")
        loaded = self.store.get(first["id"])
        self.assertEqual(loaded["settings"]["aspect"], "16:9")
        self.assertEqual([p["id"] for p in self.store.list()], [second["id"], first["id"]])

    def test_update_and_archive_are_transactional(self):
        project = self.store.create("Rascunho")
        updated = self.store.update(project["id"], name="Filme", status="archived")
        self.assertEqual(updated["name"], "Filme")
        self.store.archive(project["id"])
        self.assertEqual(self.store.list(), [])
        with self.assertRaises(ProjectNotFound):
            self.store.get(project["id"])

