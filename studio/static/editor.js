/* H3 Studio timeline editor — project, timeline, inspector and export.
 *
 * Static labels come from data-i18n attributes applied by i18n.js; everything
 * rendered here goes through tr(), and the page repaints when the shared
 * dictionary announces a language change.
 */
(() => {
  "use strict";

  const state = {
    projects: [],
    project: null,
    media: [],
    selected: null, // { kind: 'clip' | 'audio' | 'title', id }
  };

  const $ = (id) => document.getElementById(id);

  const tr = (key, fallback, vars) => {
    let raw = fallback;
    if (typeof window.t === "function") {
      const value = window.t(key);
      if (typeof value === "string" && value !== key) raw = value;
    }
    if (!vars) return raw;
    return Object.entries(vars).reduce((text, [name, value]) => text.replace(`{${name}}`, value), raw);
  };

  const status = (message, kind) => {
    const node = $("ed-status");
    node.textContent = message || "";
    node.className = "ed-status" + (kind ? " " + kind : "");
  };

  async function api(method, path, body) {
    const response = await fetch(path, {
      method,
      headers: body ? { "Content-Type": "application/json" } : undefined,
      body: body ? JSON.stringify(body) : undefined,
    });
    let payload = null;
    try {
      payload = await response.json();
    } catch (_) {
      payload = null;
    }
    if (!response.ok) {
      const detail = payload && payload.detail ? payload.detail : `HTTP ${response.status}`;
      throw new Error(typeof detail === "string" ? detail : JSON.stringify(detail));
    }
    return payload;
  }

  const fmt = (seconds) => `${Number(seconds || 0).toFixed(1)}s`;

  function timelineDuration(project) {
    const clips = (project.clips || []).reduce((sum, clip) => sum + (clip.out - clip.in), 0);
    const audio = Math.max(0, ...(project.audio || []).map((item) => item.start + (item.out - item.in)));
    const titles = Math.max(0, ...(project.titles || []).map((item) => item.start + item.duration));
    return Math.max(clips, audio, titles);
  }

  // ---------------------------------------------------------------- rendering

  function renderProjects() {
    const list = $("ed-projects");
    list.innerHTML = "";
    state.projects.forEach((project) => {
      const item = document.createElement("li");
      if (state.project && state.project.id === project.id) item.className = "on";
      const name = document.createElement("button");
      name.type = "button";
      name.className = "ed-btn ed-item-name";
      name.textContent = `${project.name} · ${fmt(project.duration)}`;
      name.addEventListener("click", () => openProject(project.id));
      item.appendChild(name);
      list.appendChild(item);
    });
    if (!state.projects.length) {
      const empty = document.createElement("li");
      empty.textContent = tr("editor.noProjects", "No projects yet.");
      list.appendChild(empty);
    }
  }

  function renderMedia() {
    const list = $("ed-media");
    list.innerHTML = "";
    state.media.forEach((item) => {
      const row = document.createElement("li");
      const name = document.createElement("span");
      name.className = "ed-item-name";
      name.textContent = item.label || item.id.slice(0, 8);
      name.title = item.label || "";
      const actions = document.createElement("div");
      actions.className = "ed-row";
      const addVideo = document.createElement("button");
      addVideo.type = "button";
      addVideo.className = "ed-btn";
      addVideo.textContent = tr("editor.addVideo", "+ Video");
      addVideo.disabled = !state.project;
      addVideo.addEventListener("click", () => addClip(item.id));
      const addAudio = document.createElement("button");
      addAudio.type = "button";
      addAudio.className = "ed-btn";
      addAudio.textContent = tr("editor.addAudio", "+ Audio");
      addAudio.disabled = !state.project;
      addAudio.addEventListener("click", () => addAudioTrack(item.id));
      actions.append(addVideo, addAudio);
      row.append(name, actions);
      list.appendChild(row);
    });
    if (!state.media.length) {
      const empty = document.createElement("li");
      empty.textContent = tr("editor.noMedia", "No finished clips yet.");
      list.appendChild(empty);
    }
  }

  function renderTimeline() {
    const project = state.project;
    $("ed-name").value = project ? project.name : "";
    $("ed-aspect").value = project ? project.aspect : "16:9";
    $("ed-quality").value = project ? String(project.quality) : "736";
    $("ed-duration").textContent = project ? fmt(timelineDuration(project)) : "0.0s";
    ["ed-name", "ed-aspect", "ed-quality", "ed-delete", "ed-export", "ed-title-add"].forEach((id) => {
      $(id).disabled = !project;
    });

    renderTrack("ed-clips", project ? project.clips || [] : [], "clip", (clip) => ({
      label: clip.label,
      meta: `${fmt(clip.in)}–${fmt(clip.out)}${clip.muted ? " · " + tr("editor.muted", "Muted") : ""}`,
    }));
    renderTrack("ed-audio", project ? project.audio || [] : [], "audio", (item) => ({
      label: item.label,
      meta: `@${fmt(item.start)} · ${fmt(item.out - item.in)}`,
    }));
    renderTrack("ed-titles", project ? project.titles || [] : [], "title", (title) => ({
      label: title.text,
      meta: `@${fmt(title.start)} · ${fmt(title.duration)}`,
    }));
    renderInspector();
    renderMedia();
  }

  function renderTrack(nodeId, items, kind, describe) {
    const node = $(nodeId);
    node.innerHTML = "";
    items.forEach((item) => {
      const info = describe(item);
      const button = document.createElement("button");
      button.type = "button";
      button.className = "ed-clip";
      if (state.selected && state.selected.kind === kind && state.selected.id === item.id) {
        button.classList.add("on");
      }
      const label = document.createElement("span");
      label.className = "ed-clip-label";
      label.textContent = info.label;
      const meta = document.createElement("small");
      meta.textContent = info.meta;
      button.append(label, meta);
      button.addEventListener("click", () => {
        state.selected = { kind, id: item.id };
        if (kind === "clip") previewClip(item);
        renderTimeline();
      });
      node.appendChild(button);
    });
    if (!items.length) {
      const empty = document.createElement("p");
      empty.className = "ed-hint";
      empty.textContent = kind === "clip"
        ? tr("editor.addClips", "Add clips from the media list.")
        : tr("editor.nothingHere", "Nothing here yet.");
      node.appendChild(empty);
    }
  }

  function paintPreviewHint(clip) {
    const hint = $("ed-preview-hint");
    if (!clip) hint.textContent = tr("editor.previewHint", "Select a clip to preview it.");
    else if (!clip.job_id) hint.textContent = tr("editor.noPreview", "This clip has no gallery source to preview.");
    else {
      hint.textContent = tr("editor.previewing", "Previewing {label} ({range}).", {
        label: clip.label,
        range: `${fmt(clip.in)}–${fmt(clip.out)}`,
      });
    }
  }

  function previewClip(clip) {
    const video = $("ed-video");
    if (clip && clip.job_id) {
      const url = `/api/gallery/${clip.job_id}/video`;
      if (video.getAttribute("src") !== url) video.src = url;
    }
    paintPreviewHint(clip);
  }

  function selectedClip() {
    const project = state.project;
    const selected = state.selected;
    if (!project || !selected || selected.kind !== "clip") return null;
    return (project.clips || []).find((clip) => clip.id === selected.id) || null;
  }

  // --------------------------------------------------------------- inspector

  function field(label, input) {
    const wrap = document.createElement("label");
    wrap.className = "ed-field";
    const caption = document.createElement("span");
    caption.textContent = label;
    wrap.append(caption, input);
    return wrap;
  }

  function numberInput(value, step, min) {
    const input = document.createElement("input");
    input.type = "number";
    input.value = String(value);
    input.step = String(step);
    if (min !== undefined) input.min = String(min);
    return input;
  }

  function renderInspector() {
    const body = $("ed-inspector-body");
    body.innerHTML = "";
    const project = state.project;
    const selected = state.selected;
    if (!project || !selected) {
      const hint = document.createElement("p");
      hint.className = "ed-hint";
      hint.textContent = tr("editor.selectItem", "Select a clip, audio item or title.");
      body.appendChild(hint);
      return;
    }

    const collection = selected.kind === "clip" ? project.clips : selected.kind === "audio" ? project.audio : project.titles;
    const item = (collection || []).find((entry) => entry.id === selected.id);
    if (!item) {
      state.selected = null;
      return;
    }

    const label = document.createElement("input");
    label.type = "text";
    label.value = selected.kind === "title" ? item.text : item.label;
    label.addEventListener("change", () => patch(selected, selected.kind === "title" ? { text: label.value } : { label: label.value }));

    const start = numberInput(selected.kind === "title" ? item.start : item.in, 0.1, 0);
    start.addEventListener("change", () => patch(selected, selected.kind === "title" ? { start: Number(start.value) } : { in: Number(start.value) }));

    const end = numberInput(selected.kind === "title" ? item.duration : item.out, 0.1, 0);
    end.addEventListener("change", () => patch(selected, selected.kind === "title" ? { duration: Number(end.value) } : { out: Number(end.value) }));

    body.append(
      field(selected.kind === "title" ? tr("editor.text", "Text") : tr("editor.label", "Label"), label),
      field(selected.kind === "title" ? tr("editor.startS", "Start (s)") : tr("editor.trimIn", "Trim in (s)"), start),
      field(selected.kind === "title" ? tr("editor.durationS", "Duration (s)") : tr("editor.trimOut", "Trim out (s)"), end),
    );

    if (selected.kind !== "title") {
      const volume = numberInput(item.volume, 0.05, 0);
      volume.addEventListener("change", () => patch(selected, { volume: Number(volume.value) }));
      const muted = document.createElement("input");
      muted.type = "checkbox";
      muted.checked = Boolean(item.muted);
      muted.addEventListener("change", () => patch(selected, { muted: muted.checked }));
      body.append(field(tr("editor.volume", "Volume (0–2)"), volume), field(tr("editor.muted", "Muted"), muted));
    }

    const actions = document.createElement("div");
    actions.className = "ed-row";
    if (selected.kind === "clip") {
      const index = project.clips.findIndex((entry) => entry.id === item.id);
      const left = document.createElement("button");
      left.type = "button";
      left.className = "ed-btn";
      left.textContent = tr("editor.moveLeft", "← Move left");
      left.disabled = index <= 0;
      left.addEventListener("click", () => move(item.id, index - 1));
      const right = document.createElement("button");
      right.type = "button";
      right.className = "ed-btn";
      right.textContent = tr("editor.moveRight", "Move right →");
      right.disabled = index >= project.clips.length - 1;
      right.addEventListener("click", () => move(item.id, index + 1));
      actions.append(left, right);
    }
    const remove = document.createElement("button");
    remove.type = "button";
    remove.className = "ed-btn ed-btn-danger";
    remove.textContent = tr("editor.remove", "Remove");
    remove.addEventListener("click", () => removeSelected());
    actions.appendChild(remove);
    body.appendChild(actions);
  }

  // ------------------------------------------------------------------ actions

  function applyProject(payload) {
    state.project = payload.project || payload;
    renderTimeline();
    renderProjects();
  }

  async function refreshProjects() {
    const payload = await api("GET", "/api/editor/projects");
    state.projects = payload.projects || [];
    renderProjects();
  }

  async function refreshMedia() {
    const payload = await api("GET", "/api/editor/media");
    state.media = payload.items || [];
    renderMedia();
  }

  async function openProject(id) {
    try {
      state.project = await api("GET", `/api/editor/projects/${id}`);
      state.selected = null;
      $("ed-video").removeAttribute("src");
      paintPreviewHint(null);
      status("");
      renderTimeline();
      renderProjects();
    } catch (error) {
      status(error.message, "error");
    }
  }

  async function createProject() {
    const name = $("ed-new-name").value.trim() || "Untitled";
    try {
      const project = await api("POST", "/api/editor/projects", { name, aspect: "16:9", quality: 736 });
      $("ed-new-name").value = "";
      await refreshProjects();
      await openProject(project.id);
      status(tr("editor.created", "Project created."), "ok");
    } catch (error) {
      status(error.message, "error");
    }
  }

  async function addClip(jobId) {
    if (!state.project) return;
    try {
      const payload = await api("POST", `/api/editor/projects/${state.project.id}/clips`, { job_id: jobId });
      applyProject(payload);
      status(tr("editor.clipAdded", "Clip added."), "ok");
    } catch (error) {
      status(error.message, "error");
    }
  }

  async function addAudioTrack(jobId) {
    if (!state.project) return;
    try {
      const payload = await api("POST", `/api/editor/projects/${state.project.id}/audio`, { job_id: jobId, start: 0 });
      applyProject(payload);
      status(tr("editor.audioAdded", "Audio added."), "ok");
    } catch (error) {
      status(error.message, "error");
    }
  }

  function pathFor(kind, id) {
    const base = `/api/editor/projects/${state.project.id}`;
    if (kind === "clip") return `${base}/clips/${id}`;
    if (kind === "audio") return `${base}/audio/${id}`;
    return `${base}/titles/${id}`;
  }

  async function patch(selected, changes) {
    try {
      const payload = await api("PATCH", pathFor(selected.kind, selected.id), changes);
      applyProject(payload);
      status(tr("editor.saved", "Saved."), "ok");
    } catch (error) {
      status(error.message, "error");
      renderTimeline();
    }
  }

  async function move(clipId, index) {
    try {
      const payload = await api("POST", `/api/editor/projects/${state.project.id}/clips/${clipId}/move`, { index });
      applyProject(payload);
    } catch (error) {
      status(error.message, "error");
    }
  }

  async function removeSelected() {
    if (!state.selected) return;
    try {
      const payload = await api("DELETE", pathFor(state.selected.kind, state.selected.id));
      state.selected = null;
      applyProject(payload);
      status(tr("editor.removed", "Removed."), "ok");
    } catch (error) {
      status(error.message, "error");
    }
  }

  async function addTitle() {
    if (!state.project) return;
    try {
      const payload = await api("POST", `/api/editor/projects/${state.project.id}/titles`, {
        text: $("ed-title-text").value,
        start: Number($("ed-title-start").value || 0),
        duration: Number($("ed-title-duration").value || 3),
      });
      $("ed-title-text").value = "";
      applyProject(payload);
      status(tr("editor.titleAdded", "Title added."), "ok");
    } catch (error) {
      status(error.message, "error");
    }
  }

  async function patchProject(changes) {
    if (!state.project) return;
    try {
      const payload = await api("PATCH", `/api/editor/projects/${state.project.id}`, changes);
      applyProject(payload);
      await refreshProjects();
    } catch (error) {
      status(error.message, "error");
    }
  }

  async function deleteProject() {
    if (!state.project) return;
    const question = tr("editor.confirmDelete", 'Delete project "{name}"? Rendered clips are not touched.', { name: state.project.name });
    if (!window.confirm(question)) return;
    try {
      await api("DELETE", `/api/editor/projects/${state.project.id}`);
      state.project = null;
      state.selected = null;
      await refreshProjects();
      renderTimeline();
      status(tr("editor.deleted", "Project deleted."), "ok");
    } catch (error) {
      status(error.message, "error");
    }
  }

  async function exportProject() {
    if (!state.project) return;
    const button = $("ed-export");
    button.disabled = true;
    status(tr("editor.exporting", "Exporting… this can take a while for long timelines."));
    try {
      const result = await api("POST", `/api/editor/projects/${state.project.id}/export`);
      const warnings = (result.warnings || []).join(" ");
      status(
        `${tr("editor.exportReady", "Export ready ({duration}).", { duration: fmt(result.duration) })} ${warnings}`.trim(),
        warnings ? "error" : "ok",
      );
      const link = document.createElement("a");
      link.href = result.url;
      link.textContent = tr("editor.download", "Download MP4");
      link.className = "ed-btn";
      $("ed-status").append(" ", link);
    } catch (error) {
      status(error.message, "error");
    } finally {
      button.disabled = false;
    }
  }

  // -------------------------------------------------------------------- wiring

  function init() {
    $("ed-create").addEventListener("click", createProject);
    $("ed-title-add").addEventListener("click", addTitle);
    $("ed-export").addEventListener("click", exportProject);
    $("ed-delete").addEventListener("click", deleteProject);
    $("ed-name").addEventListener("change", () => patchProject({ name: $("ed-name").value }));
    $("ed-aspect").addEventListener("change", () => patchProject({ aspect: $("ed-aspect").value }));
    $("ed-quality").addEventListener("change", () => patchProject({ quality: Number($("ed-quality").value) }));

    const lang = $("ed-lang");
    if (typeof window.h3Lang === "function") lang.value = window.h3Lang();
    lang.addEventListener("change", () => {
      if (typeof window.setH3Lang === "function") window.setH3Lang(lang.value);
    });
    document.addEventListener("h3-lang", (event) => {
      const next = event && event.detail && event.detail.lang;
      if (next) lang.value = next;
      renderTimeline();
      renderProjects();
      paintPreviewHint(selectedClip());
    });

    paintPreviewHint(null);
    renderTimeline();
    Promise.all([refreshProjects(), refreshMedia()])
      .then(() => {
        if (state.projects.length) openProject(state.projects[0].id);
      })
      .catch((error) => status(error.message, "error"));
  }

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", init);
  } else {
    init();
  }
})();
