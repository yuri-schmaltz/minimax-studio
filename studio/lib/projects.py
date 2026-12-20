"""Persistent project domain for H3 Studio.

The project database stores creative decisions and relationships. Media files
remain in the existing data directories and are referenced by logical paths.
SQLite is the default local backend; the schema is intentionally portable to
PostgreSQL later.
"""
from __future__ import annotations

import json
import sqlite3
import time
import uuid
from pathlib import Path
from typing import Any

SCHEMA_VERSION = 3


def _now() -> float:
    return time.time()


def _id() -> str:
    return uuid.uuid4().hex


def _json(value: Any) -> str:
    return json.dumps(value if value is not None else {}, ensure_ascii=False, separators=(",", ":"))


class ProjectNotFound(LookupError):
    pass


class ProjectStore:
    def __init__(self, data_dir: Path):
        self.data_dir = Path(data_dir)
        self.path = self.data_dir / "studio.db"

    def _connect(self) -> sqlite3.Connection:
        self.data_dir.mkdir(parents=True, exist_ok=True)
        db = sqlite3.connect(self.path, timeout=30, isolation_level=None)
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA foreign_keys = ON")
        db.execute("PRAGMA journal_mode = WAL")
        db.execute("PRAGMA busy_timeout = 30000")
        return db

    def migrate(self) -> None:
        with self._connect() as db:
            db.executescript("""
            CREATE TABLE IF NOT EXISTS schema_migrations (
              version INTEGER PRIMARY KEY,
              applied_at REAL NOT NULL
            );
            CREATE TABLE IF NOT EXISTS projects (
              id TEXT PRIMARY KEY,
              name TEXT NOT NULL,
              description TEXT NOT NULL DEFAULT '',
              status TEXT NOT NULL DEFAULT 'active',
              schema_version INTEGER NOT NULL DEFAULT 1,
              created_at REAL NOT NULL,
              updated_at REAL NOT NULL,
              deleted_at REAL
            );
            CREATE TABLE IF NOT EXISTS project_settings (
              project_id TEXT PRIMARY KEY REFERENCES projects(id) ON DELETE CASCADE,
              settings_json TEXT NOT NULL DEFAULT '{}',
              updated_at REAL NOT NULL
            );
            CREATE TABLE IF NOT EXISTS project_assets (
              id TEXT PRIMARY KEY,
              project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
              kind TEXT NOT NULL,
              logical_path TEXT NOT NULL,
              sha256 TEXT,
              metadata_json TEXT NOT NULL DEFAULT '{}',
              created_at REAL NOT NULL
            );
            CREATE TABLE IF NOT EXISTS project_events (
              id INTEGER PRIMARY KEY AUTOINCREMENT,
              project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
              event_type TEXT NOT NULL,
              payload_json TEXT NOT NULL DEFAULT '{}',
              created_at REAL NOT NULL
            );
            CREATE TABLE IF NOT EXISTS project_scenes (
              id TEXT PRIMARY KEY,
              project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
              position INTEGER NOT NULL DEFAULT 0,
              title TEXT NOT NULL,
              prompt TEXT NOT NULL DEFAULT '',
              status TEXT NOT NULL DEFAULT 'draft',
              metadata_json TEXT NOT NULL DEFAULT '{}',
              created_at REAL NOT NULL,
              updated_at REAL NOT NULL
            );
            CREATE INDEX IF NOT EXISTS idx_scenes_project_position ON project_scenes(project_id, position);
            CREATE TABLE IF NOT EXISTS project_takes (
              id TEXT PRIMARY KEY,
              project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
              scene_id TEXT NOT NULL REFERENCES project_scenes(id) ON DELETE CASCADE,
              version INTEGER NOT NULL,
              status TEXT NOT NULL DEFAULT 'queued',
              prompt TEXT NOT NULL DEFAULT '',
              job_id TEXT,
              output_path TEXT,
              metadata_json TEXT NOT NULL DEFAULT '{}',
              created_at REAL NOT NULL,
              updated_at REAL NOT NULL,
              UNIQUE(scene_id, version)
            );
            CREATE INDEX IF NOT EXISTS idx_takes_scene_version ON project_takes(scene_id, version DESC);
            CREATE INDEX IF NOT EXISTS idx_projects_updated ON projects(updated_at DESC);
            CREATE INDEX IF NOT EXISTS idx_assets_project ON project_assets(project_id, created_at);
            CREATE INDEX IF NOT EXISTS idx_events_project ON project_events(project_id, created_at);
            """)
            if db.execute("SELECT 1 FROM schema_migrations WHERE version = ?", (SCHEMA_VERSION,)).fetchone() is None:
                db.execute("INSERT INTO schema_migrations(version, applied_at) VALUES (?, ?)", (SCHEMA_VERSION, _now()))

    @staticmethod
    def _row(row: sqlite3.Row) -> dict[str, Any]:
        return dict(row)

    def create(self, name: str, description: str = "", settings: dict[str, Any] | None = None) -> dict[str, Any]:
        name = str(name or "").strip()[:200]
        if not name:
            raise ValueError("Project name cannot be empty")
        now, project_id = _now(), _id()
        with self._connect() as db:
            db.execute("BEGIN IMMEDIATE")
            db.execute("INSERT INTO projects VALUES (?, ?, ?, 'active', ?, ?, ?, NULL)",
                       (project_id, name, str(description or "").strip()[:2000], SCHEMA_VERSION, now, now))
            db.execute("INSERT INTO project_settings VALUES (?, ?, ?)", (project_id, _json(settings), now))
            db.execute("INSERT INTO project_events(project_id, event_type, payload_json, created_at) VALUES (?, 'created', '{}', ?)", (project_id, now))
            db.commit()
        return self.get(project_id)

    def list(self, include_archived: bool = False) -> list[dict[str, Any]]:
        with self._connect() as db:
            where = "" if include_archived else "WHERE deleted_at IS NULL AND status = 'active'"
            return [self._row(r) for r in db.execute(f"SELECT * FROM projects {where} ORDER BY updated_at DESC")]

    def get(self, project_id: str) -> dict[str, Any]:
        with self._connect() as db:
            row = db.execute("SELECT p.*, s.settings_json FROM projects p LEFT JOIN project_settings s ON s.project_id = p.id WHERE p.id = ?", (project_id,)).fetchone()
            if row is None or row["deleted_at"] is not None:
                raise ProjectNotFound(project_id)
            result = self._row(row)
            result["settings"] = json.loads(result.pop("settings_json") or "{}")
            result["assets"] = [self._row(a) for a in db.execute("SELECT * FROM project_assets WHERE project_id = ? ORDER BY created_at", (project_id,))]
            return result

    def add_asset(self, project_id: str, *, kind: str, logical_path: str, sha256: str | None = None,
                  metadata: dict[str, Any] | None = None) -> dict[str, Any]:
        self.get(project_id)
        asset_id, now = _id(), _now()
        with self._connect() as db:
            db.execute("BEGIN IMMEDIATE")
            db.execute("INSERT INTO project_assets VALUES (?, ?, ?, ?, ?, ?, ?)",
                       (asset_id, project_id, str(kind or "general")[:50], str(logical_path), sha256, _json(metadata), now))
            db.execute("UPDATE projects SET updated_at=? WHERE id=?", (now, project_id))
            db.execute("INSERT INTO project_events(project_id,event_type,payload_json,created_at) VALUES(?, 'asset_added', ?, ?)", (project_id, _json({"asset_id": asset_id}), now))
            db.commit()
        return self.get(project_id)["assets"][-1]

    def add_scene(self, project_id: str, *, title: str, prompt: str = "", metadata: dict[str, Any] | None = None) -> dict[str, Any]:
        self.get(project_id)
        title = str(title or "").strip()[:200]
        if not title:
            raise ValueError("Scene title cannot be empty")
        scene_id, now = _id(), _now()
        with self._connect() as db:
            position = int(db.execute("SELECT COALESCE(MAX(position), -1) + 1 FROM project_scenes WHERE project_id=?", (project_id,)).fetchone()[0])
            db.execute("BEGIN IMMEDIATE")
            db.execute("INSERT INTO project_scenes VALUES (?, ?, ?, ?, ?, 'draft', ?, ?, ?)",
                       (scene_id, project_id, position, title, str(prompt or "")[:10000], _json(metadata), now, now))
            db.execute("UPDATE projects SET updated_at=? WHERE id=?", (now, project_id))
            db.execute("INSERT INTO project_events(project_id,event_type,payload_json,created_at) VALUES(?, 'scene_added', ?, ?)", (project_id, _json({"scene_id": scene_id}), now))
            db.commit()
        with self._connect() as db:
            row = self._row(db.execute("SELECT * FROM project_scenes WHERE id=?", (scene_id,)).fetchone())
        row["metadata"] = json.loads(row.pop("metadata_json") or "{}")
        return row

    def scenes(self, project_id: str) -> list[dict[str, Any]]:
        self.get(project_id)
        with self._connect() as db:
            rows = [self._row(r) for r in db.execute("SELECT * FROM project_scenes WHERE project_id=? ORDER BY position, created_at", (project_id,))]
        for row in rows:
            row["metadata"] = json.loads(row.pop("metadata_json") or "{}")
        return rows

    def update_scene(self, project_id: str, scene_id: str, *, title: str | None = None,
                     prompt: str | None = None, status: str | None = None) -> dict[str, Any]:
        if not self.scene_belongs_to(project_id, scene_id):
            raise ProjectNotFound(scene_id)
        values = {"title": title, "prompt": prompt, "status": status}
        values = {key: value for key, value in values.items() if value is not None}
        if "title" in values:
            values["title"] = str(values["title"]).strip()[:200]
            if not values["title"]:
                raise ValueError("Scene title cannot be empty")
        if "prompt" in values: values["prompt"] = str(values["prompt"])[:10000]
        if "status" in values and values["status"] not in ("draft", "ready", "archived"): values.pop("status")
        if values:
            now = _now()
            with self._connect() as db:
                db.execute("BEGIN IMMEDIATE")
                db.execute(f"UPDATE project_scenes SET {', '.join(f'{k}=?' for k in values)}, updated_at=? WHERE id=? AND project_id=?",
                           (*values.values(), now, scene_id, project_id))
                db.execute("UPDATE projects SET updated_at=? WHERE id=?", (now, project_id))
                db.commit()
        with self._connect() as db:
            row = self._row(db.execute("SELECT * FROM project_scenes WHERE id=?", (scene_id,)).fetchone())
        row["metadata"] = json.loads(row.pop("metadata_json") or "{}")
        return row

    def scene_belongs_to(self, project_id: str, scene_id: str) -> bool:
        self.get(project_id)
        with self._connect() as db:
            return db.execute("SELECT 1 FROM project_scenes WHERE id=? AND project_id=?", (scene_id, project_id)).fetchone() is not None

    def create_take(self, project_id: str, scene_id: str, *, prompt: str = "", metadata: dict[str, Any] | None = None) -> dict[str, Any]:
        if not self.scene_belongs_to(project_id, scene_id):
            raise ProjectNotFound(scene_id)
        take_id, now = _id(), _now()
        with self._connect() as db:
            db.execute("BEGIN IMMEDIATE")
            version = int(db.execute("SELECT COALESCE(MAX(version), 0) + 1 FROM project_takes WHERE scene_id=?", (scene_id,)).fetchone()[0])
            db.execute("INSERT INTO project_takes VALUES (?, ?, ?, ?, 'queued', ?, NULL, NULL, ?, ?, ?)",
                       (take_id, project_id, scene_id, version, str(prompt or "")[:10000], _json(metadata), now, now))
            db.execute("UPDATE projects SET updated_at=? WHERE id=?", (now, project_id))
            db.execute("INSERT INTO project_events(project_id,event_type,payload_json,created_at) VALUES(?, 'take_created', ?, ?)", (project_id, _json({"take_id": take_id, "scene_id": scene_id}), now))
            db.commit()
        return self.get_take(project_id, take_id)

    def get_take(self, project_id: str, take_id: str) -> dict[str, Any]:
        self.get(project_id)
        with self._connect() as db:
            row = db.execute("SELECT * FROM project_takes WHERE id=? AND project_id=?", (take_id, project_id)).fetchone()
        if row is None:
            raise ProjectNotFound(take_id)
        result = self._row(row)
        result["metadata"] = json.loads(result.pop("metadata_json") or "{}")
        return result

    def take_belongs_to(self, project_id: str, take_id: str) -> bool:
        with self._connect() as db:
            return db.execute("SELECT 1 FROM project_takes WHERE id=? AND project_id=?", (take_id, project_id)).fetchone() is not None

    def takes(self, project_id: str, scene_id: str) -> list[dict[str, Any]]:
        if not self.scene_belongs_to(project_id, scene_id):
            raise ProjectNotFound(scene_id)
        with self._connect() as db:
            rows = [self._row(r) for r in db.execute("SELECT * FROM project_takes WHERE project_id=? AND scene_id=? ORDER BY version DESC", (project_id, scene_id))]
        for row in rows:
            row["metadata"] = json.loads(row.pop("metadata_json") or "{}")
        return rows

    def update_take(self, project_id: str, take_id: str, **changes: Any) -> dict[str, Any]:
        current = self.get_take(project_id, take_id)
        allowed = {"status", "job_id", "output_path", "prompt"}
        changes = {key: value for key, value in changes.items() if key in allowed and value is not None}
        if changes:
            now = _now()
            assignments = ", ".join(f"{key}=?" for key in changes)
            with self._connect() as db:
                db.execute("BEGIN IMMEDIATE")
                db.execute(f"UPDATE project_takes SET {assignments}, updated_at=? WHERE id=? AND project_id=?", (*changes.values(), now, take_id, project_id))
                db.execute("UPDATE projects SET updated_at=? WHERE id=?", (now, project_id))
                db.commit()
        return self.get_take(project_id, take_id)

    def sync_take_job(self, project_id: str, take_id: str, *, status: str, job_id: str | None = None,
                      output_path: str | None = None) -> None:
        """Idempotently mirror queue state without creating an event per progress tick."""
        now = _now()
        with self._connect() as db:
            db.execute("UPDATE project_takes SET status=?, job_id=COALESCE(?, job_id), output_path=COALESCE(?, output_path), updated_at=? WHERE id=? AND project_id=?",
                       (status, job_id, output_path, now, take_id, project_id))
            db.execute("UPDATE projects SET updated_at=? WHERE id=?", (now, project_id))

    def update(self, project_id: str, *, name: str | None = None, description: str | None = None,
               status: str | None = None, settings: dict[str, Any] | None = None) -> dict[str, Any]:
        current = self.get(project_id)
        values = {"name": current["name"], "description": current["description"], "status": current["status"]}
        if name is not None:
            values["name"] = str(name).strip()[:200]
            if not values["name"]:
                raise ValueError("Project name cannot be empty")
        if description is not None: values["description"] = str(description).strip()[:2000]
        if status is not None and status in ("active", "archived"): values["status"] = status
        now = _now()
        with self._connect() as db:
            db.execute("BEGIN IMMEDIATE")
            db.execute("UPDATE projects SET name=?, description=?, status=?, updated_at=? WHERE id=?", (*values.values(), now, project_id))
            if settings is not None:
                db.execute("UPDATE project_settings SET settings_json=?, updated_at=? WHERE project_id=?", (_json(settings), now, project_id))
            db.execute("INSERT INTO project_events(project_id, event_type, payload_json, created_at) VALUES (?, 'updated', ?, ?)", (project_id, _json(values), now))
            db.commit()
        return self.get(project_id)

    def archive(self, project_id: str) -> dict[str, Any]:
        self.get(project_id)
        now = _now()
        with self._connect() as db:
            db.execute("BEGIN IMMEDIATE")
            db.execute("UPDATE projects SET status='archived', deleted_at=?, updated_at=? WHERE id=?", (now, now, project_id))
            db.execute("INSERT INTO project_events(project_id, event_type, payload_json, created_at) VALUES (?, 'archived', '{}', ?)", (project_id, now))
            db.commit()
        return {"id": project_id, "archived": True}

