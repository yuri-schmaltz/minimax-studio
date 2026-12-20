from __future__ import annotations

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from lib.projects import ProjectNotFound, ProjectStore


class ProjectCreate(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    description: str = Field(default="", max_length=2000)
    settings: dict = Field(default_factory=dict)


class ProjectPatch(BaseModel):
    name: str | None = Field(default=None, max_length=200)
    description: str | None = Field(default=None, max_length=2000)
    status: str | None = None
    settings: dict | None = None


class AssetCreate(BaseModel):
    kind: str = "general"
    logical_path: str = Field(min_length=1, max_length=2000)
    sha256: str | None = None
    metadata: dict = Field(default_factory=dict)


class SceneCreate(BaseModel):
    title: str = Field(min_length=1, max_length=200)
    prompt: str = Field(default="", max_length=10000)
    metadata: dict = Field(default_factory=dict)


class ScenePatch(BaseModel):
    title: str | None = Field(default=None, max_length=200)
    prompt: str | None = Field(default=None, max_length=10000)
    status: str | None = None


class TakeCreate(BaseModel):
    prompt: str = Field(default="", max_length=10000)
    metadata: dict = Field(default_factory=dict)


class TakePatch(BaseModel):
    status: str | None = None
    job_id: str | None = None
    output_path: str | None = None
    prompt: str | None = Field(default=None, max_length=10000)


def create_router(store: ProjectStore) -> APIRouter:
    router = APIRouter(prefix="/api/projects", tags=["projects"])

    @router.get("")
    async def list_projects(include_archived: bool = False):
        return {"projects": store.list(include_archived)}

    @router.post("", status_code=201)
    async def create_project(body: ProjectCreate):
        try:
            return store.create(body.name, body.description, body.settings)
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc

    @router.get("/{project_id}")
    async def get_project(project_id: str):
        try:
            return store.get(project_id)
        except ProjectNotFound as exc:
            raise HTTPException(404, "Project not found") from exc

    @router.patch("/{project_id}")
    async def update_project(project_id: str, body: ProjectPatch):
        try:
            return store.update(project_id, **body.model_dump(exclude_unset=True))
        except ProjectNotFound as exc:
            raise HTTPException(404, "Project not found") from exc
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc

    @router.delete("/{project_id}")
    async def archive_project(project_id: str):
        try:
            return store.archive(project_id)
        except ProjectNotFound as exc:
            raise HTTPException(404, "Project not found") from exc

    @router.get("/{project_id}/scenes")
    async def list_scenes(project_id: str):
        try:
            return {"scenes": store.scenes(project_id)}
        except ProjectNotFound as exc:
            raise HTTPException(404, "Project not found") from exc

    @router.post("/{project_id}/scenes", status_code=201)
    async def create_scene(project_id: str, body: SceneCreate):
        try:
            return store.add_scene(project_id, title=body.title, prompt=body.prompt, metadata=body.metadata)
        except ProjectNotFound as exc:
            raise HTTPException(404, "Project not found") from exc
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc

    @router.patch("/{project_id}/scenes/{scene_id}")
    async def update_scene(project_id: str, scene_id: str, body: ScenePatch):
        try:
            return store.update_scene(project_id, scene_id, **body.model_dump(exclude_unset=True))
        except ProjectNotFound as exc:
            raise HTTPException(404, "Project or scene not found") from exc
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc

    @router.post("/{project_id}/assets", status_code=201)
    async def create_asset(project_id: str, body: AssetCreate):
        try:
            return store.add_asset(project_id, kind=body.kind, logical_path=body.logical_path,
                                   sha256=body.sha256, metadata=body.metadata)
        except ProjectNotFound as exc:
            raise HTTPException(404, "Project not found") from exc

    @router.get("/{project_id}/scenes/{scene_id}/takes")
    async def list_takes(project_id: str, scene_id: str):
        try:
            return {"takes": store.takes(project_id, scene_id)}
        except ProjectNotFound as exc:
            raise HTTPException(404, "Project or scene not found") from exc

    @router.post("/{project_id}/scenes/{scene_id}/takes", status_code=201)
    async def create_take(project_id: str, scene_id: str, body: TakeCreate):
        try:
            return store.create_take(project_id, scene_id, prompt=body.prompt, metadata=body.metadata)
        except ProjectNotFound as exc:
            raise HTTPException(404, "Project or scene not found") from exc

    @router.patch("/{project_id}/takes/{take_id}")
    async def update_take(project_id: str, take_id: str, body: TakePatch):
        try:
            return store.update_take(project_id, take_id, **body.model_dump(exclude_unset=True))
        except ProjectNotFound as exc:
            raise HTTPException(404, "Project or take not found") from exc

    return router
