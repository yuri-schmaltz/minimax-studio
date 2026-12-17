"""HTTP surface for the timeline editor."""
from __future__ import annotations

import asyncio
import re
from pathlib import Path

from fastapi import APIRouter, Body, HTTPException
from fastapi.responses import FileResponse

from . import editor


def create_router(data_dir, gallery=None, comfy_output=None):
    """``gallery`` is an optional callable returning the Studio gallery list."""
    router = APIRouter(prefix="/api/editor")
    data_dir = Path(data_dir)
    comfy_output = Path(comfy_output) if comfy_output else None

    def _load(project_id: str) -> dict:
        try:
            return editor.load(data_dir, project_id)
        except editor.EditorError as exc:
            raise HTTPException(404 if "not found" in str(exc).lower() else 400, str(exc)) from exc

    def _save(project: dict) -> dict:
        try:
            return editor.save(data_dir, project)
        except editor.EditorError as exc:
            raise HTTPException(400, str(exc)) from exc

    def _fail(exc: editor.EditorError) -> HTTPException:
        return HTTPException(404 if "not found" in str(exc).lower() else 400, str(exc))

    @router.get("/projects")
    async def list_projects():
        return {"projects": await asyncio.to_thread(editor.list_projects, data_dir)}

    @router.post("/projects")
    async def create_project(body: dict = Body(default={})):
        try:
            project = editor.new_project(
                body.get("name") or "Untitled",
                body.get("aspect") or "16:9",
                body.get("quality") or 736,
            )
        except editor.EditorError as exc:
            raise HTTPException(400, str(exc)) from exc
        return _save(project)

    @router.get("/projects/{project_id}")
    async def get_project(project_id: str):
        return _load(project_id)

    @router.patch("/projects/{project_id}")
    async def patch_project(project_id: str, body: dict = Body(...)):
        project = _load(project_id)
        try:
            editor.update_project(project, body)
        except editor.EditorError as exc:
            raise _fail(exc) from exc
        return _save(project)

    @router.delete("/projects/{project_id}")
    async def delete_project(project_id: str):
        try:
            await asyncio.to_thread(editor.delete, data_dir, project_id)
        except editor.EditorError as exc:
            raise _fail(exc) from exc
        return {"deleted": True}

    @router.post("/projects/{project_id}/clips")
    async def add_clip(project_id: str, body: dict = Body(...)):
        project = _load(project_id)
        try:
            clip = await asyncio.to_thread(
                editor.add_clip,
                data_dir,
                project,
                job_id=body.get("job_id"),
                local_path=body.get("local_path"),
                label=body.get("label"),
                comfy_output=comfy_output,
            )
        except editor.EditorError as exc:
            raise _fail(exc) from exc
        _save(project)
        return {"project": project, "clip": clip}

    @router.patch("/projects/{project_id}/clips/{clip_id}")
    async def patch_clip(project_id: str, clip_id: str, body: dict = Body(...)):
        project = _load(project_id)
        try:
            clip = editor.update_clip(project, clip_id, body)
        except editor.EditorError as exc:
            raise _fail(exc) from exc
        _save(project)
        return {"project": project, "clip": clip}

    @router.post("/projects/{project_id}/clips/{clip_id}/move")
    async def move_clip(project_id: str, clip_id: str, body: dict = Body(...)):
        project = _load(project_id)
        try:
            clips = editor.move_clip(project, clip_id, body.get("index"))
        except editor.EditorError as exc:
            raise _fail(exc) from exc
        _save(project)
        return {"project": project, "clips": clips}

    @router.delete("/projects/{project_id}/clips/{clip_id}")
    async def delete_clip(project_id: str, clip_id: str):
        project = _load(project_id)
        try:
            editor.remove_clip(project, clip_id)
        except editor.EditorError as exc:
            raise _fail(exc) from exc
        return _save(project)

    @router.post("/projects/{project_id}/audio")
    async def add_audio(project_id: str, body: dict = Body(...)):
        project = _load(project_id)
        try:
            item = await asyncio.to_thread(
                editor.add_audio,
                data_dir,
                project,
                job_id=body.get("job_id"),
                local_path=body.get("local_path"),
                label=body.get("label"),
                start=body.get("start", 0),
                comfy_output=comfy_output,
            )
        except editor.EditorError as exc:
            raise _fail(exc) from exc
        _save(project)
        return {"project": project, "audio": item}

    @router.patch("/projects/{project_id}/audio/{audio_id}")
    async def patch_audio(project_id: str, audio_id: str, body: dict = Body(...)):
        project = _load(project_id)
        try:
            item = editor.update_audio(project, audio_id, body)
        except editor.EditorError as exc:
            raise _fail(exc) from exc
        _save(project)
        return {"project": project, "audio": item}

    @router.delete("/projects/{project_id}/audio/{audio_id}")
    async def delete_audio(project_id: str, audio_id: str):
        project = _load(project_id)
        try:
            editor.remove_audio(project, audio_id)
        except editor.EditorError as exc:
            raise _fail(exc) from exc
        return _save(project)

    @router.post("/projects/{project_id}/titles")
    async def add_title(project_id: str, body: dict = Body(...)):
        project = _load(project_id)
        try:
            title = editor.add_title(
                project,
                body.get("text"),
                start=body.get("start", 0),
                duration=body.get("duration", 3),
                size=body.get("size", 48),
            )
        except editor.EditorError as exc:
            raise _fail(exc) from exc
        _save(project)
        return {"project": project, "title": title}

    @router.patch("/projects/{project_id}/titles/{title_id}")
    async def patch_title(project_id: str, title_id: str, body: dict = Body(...)):
        project = _load(project_id)
        try:
            title = editor.update_title(project, title_id, body)
        except editor.EditorError as exc:
            raise _fail(exc) from exc
        _save(project)
        return {"project": project, "title": title}

    @router.delete("/projects/{project_id}/titles/{title_id}")
    async def delete_title(project_id: str, title_id: str):
        project = _load(project_id)
        try:
            editor.remove_title(project, title_id)
        except editor.EditorError as exc:
            raise _fail(exc) from exc
        return _save(project)

    @router.post("/projects/{project_id}/export")
    async def export_project(project_id: str):
        project = _load(project_id)
        try:
            result = await asyncio.to_thread(editor.export_media, data_dir, project)
        except editor.EditorError as exc:
            raise HTTPException(400, str(exc)) from exc
        except OSError as exc:
            raise HTTPException(500, f"Export failed: {exc}") from exc
        return result

    @router.get("/exports/{key}")
    async def download_export(key: str):
        if not re.fullmatch(r"[0-9a-f]{32}", key):
            raise HTTPException(400, "Invalid export")
        path = editor.exports_dir(data_dir) / f"{key}.mp4"
        if not path.is_file():
            raise HTTPException(404, "Export not found")
        return FileResponse(path, media_type="video/mp4", filename=f"H3-Edit-{key[:8]}.mp4")

    @router.get("/media")
    async def media():
        """Finished clips the editor can import, newest first."""
        items = []
        for item in (gallery() if gallery else []) or []:
            item_id = str(item.get("id") or "")
            if not item_id:
                continue
            items.append({
                "id": item_id,
                "label": item.get("prompt") or item.get("download_name") or item_id[:8],
                "url": f"/api/gallery/{item_id}/video",
                "done_at": item.get("done_at") or item.get("created_at") or 0,
            })
        items.sort(key=lambda row: row["done_at"], reverse=True)
        return {"items": items, "count": len(items)}

    return router
