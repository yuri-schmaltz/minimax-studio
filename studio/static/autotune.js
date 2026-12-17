/* Auto-Tune and Agent Access panels.
 *
 * Self-contained on purpose: it adds two floating buttons and one modal,
 * and never touches the existing Studio scripts, so a change here cannot
 * break the Scene, Director or Music workspaces.
 */
(() => {
  "use strict";

  const state = { goal: "balanced", mode: "t2v", recommendation: null };

  const el = (tag, props = {}, children = []) => {
    const node = document.createElement(tag);
    Object.entries(props).forEach(([key, value]) => {
      if (key === "class") node.className = value;
      else if (key === "text") node.textContent = value;
      else if (key.startsWith("on") && typeof value === "function") node.addEventListener(key.slice(2), value);
      else node.setAttribute(key, value);
    });
    children.forEach((child) => node.appendChild(child));
    return node;
  };

  async function api(method, path, body) {
    const response = await fetch(path, {
      method,
      headers: body ? { "Content-Type": "application/json" } : undefined,
      body: body ? JSON.stringify(body) : undefined,
    });
    const payload = await response.json().catch(() => null);
    if (!response.ok) {
      throw new Error(payload && payload.detail ? String(payload.detail) : `HTTP ${response.status}`);
    }
    return payload;
  }

  let backdrop;
  let body;

  function openModal(title) {
    body.innerHTML = "";
    body.appendChild(el("button", { class: "h3x-close", type: "button", text: "✕", onclick: closeModal }));
    body.appendChild(el("h2", { text: title }));
    backdrop.hidden = false;
  }

  function closeModal() {
    backdrop.hidden = true;
    body.innerHTML = "";
  }

  // ------------------------------------------------------------- scene form

  function clickChip(containerId, attribute, value) {
    const chip = document.querySelector(`#${containerId} [${attribute}="${value}"]`);
    if (!chip) return false;
    chip.click();
    return true;
  }

  function setInput(id, value) {
    const input = document.getElementById(id);
    if (!input) return false;
    const option = [...(input.options || [])].find((item) => item.value === String(value) || item.textContent === String(value));
    if (input.tagName === "SELECT" && !option) return false;
    input.value = String(value);
    input.dispatchEvent(new Event("input", { bubbles: true }));
    input.dispatchEvent(new Event("change", { bubbles: true }));
    return true;
  }

  function applyToScene(settings) {
    const applied = [];
    if (clickChip("dur-chips", "data-dur", settings.duration)) applied.push("duration");
    if (clickChip("quality-chips", "data-q", settings.quality)) applied.push("quality");
    if (setInput("steps", settings.steps)) applied.push("steps");
    if (setInput("sampler", settings.sampler)) applied.push("sampler");
    if (setInput("scheduler", settings.scheduler)) applied.push("scheduler");
    return applied;
  }

  // ---------------------------------------------------------------- auto-tune

  function renderRecommendation(recommendation) {
    state.recommendation = recommendation;
    const settings = recommendation.settings || {};
    const hardware = recommendation.hardware || {};
    const list = el("ul");
    list.append(
      el("li", { text: `GPU: ${hardware.gpu_name || "not detected"}` }),
      el("li", { text: `VRAM: ${hardware.vram_total_gb ?? "?"} GB · RAM: ${hardware.ram_total_gb ?? "?"} GB` }),
      el("li", { text: `Tier: ${recommendation.tier} · goal: ${recommendation.goal}` }),
    );

    const settingsBox = el("pre", {
      text: JSON.stringify(settings, null, 2),
    });

    body.append(
      el("div", { class: "h3x-row" }, [list]),
      settingsBox,
    );

    (recommendation.warnings || []).forEach((warning) => {
      body.appendChild(el("p", { class: "h3x-warn", text: `⚠ ${warning}` }));
    });
    (recommendation.notes || []).forEach((note) => {
      body.appendChild(el("p", { text: note }));
    });

    const status = el("p", { class: "h3x-ok" });
    const apply = el("button", {
      class: "h3x-primary",
      type: "button",
      text: "Apply to Scene",
      onclick: () => {
        const applied = applyToScene(settings);
        status.textContent = applied.length
          ? `Applied: ${applied.join(", ")}.`
          : "Scene controls were not found on this page; copy the values manually.";
      },
    });
    body.append(el("div", { class: "h3x-row" }, [apply, status]));
  }

  async function loadRecommendation() {
    try {
      const recommendation = await api("POST", "/api/autotune/recommend", { goal: state.goal, mode: state.mode });
      renderRecommendation(recommendation);
    } catch (error) {
      body.appendChild(el("p", { class: "h3x-warn", text: `Auto-Tune failed: ${error.message}` }));
    }
  }

  function openAutoTune() {
    openModal("Auto-Tune");
    const goal = el("select");
    ["draft", "balanced", "quality"].forEach((value) => {
      const option = el("option", { value, text: value });
      if (value === state.goal) option.selected = true;
      goal.appendChild(option);
    });
    goal.addEventListener("change", () => { state.goal = goal.value; loadRecommendation(); });

    const mode = el("select");
    ["t2v", "i2v", "ref", "face", "v2v", "continue"].forEach((value) => {
      const option = el("option", { value, text: value });
      if (value === state.mode) option.selected = true;
      mode.appendChild(option);
    });
    mode.addEventListener("change", () => { state.mode = mode.value; loadRecommendation(); });

    body.appendChild(el("div", { class: "h3x-row" }, [
      el("label", { text: "Goal" }), goal,
      el("label", { text: "Mode" }), mode,
    ]));
    body.appendChild(el("p", { text: "Reading this machine…" }));
    loadRecommendation();
  }

  // ------------------------------------------------------------ agent access

  async function openAgentAccess() {
    openModal("Agent Access (MCP)");
    body.appendChild(el("p", { text: "Loading…" }));
    try {
      const info = await api("GET", "/api/agent-access/info");
      body.innerHTML = "";
      body.appendChild(el("button", { class: "h3x-close", type: "button", text: "✕", onclick: closeModal }));
      body.appendChild(el("h2", { text: "Agent Access (MCP)" }));
      body.appendChild(el("p", { text: "An AI agent can drive this Studio through a local MCP server. Start it from the studio folder:" }));
      body.appendChild(el("pre", { text: `${info.command}\n# H3_STUDIO_URL=${(info.env || {}).H3_STUDIO_URL || ""}` }));
      const list = el("ul");
      (info.tools || []).forEach((tool) => {
        list.appendChild(el("li", { text: `${tool.name} — ${tool.description}` }));
      });
      body.append(el("p", { text: `Protocol ${info.protocol_version}. Available tools:` }), list);
    } catch (error) {
      body.innerHTML = "";
      body.appendChild(el("button", { class: "h3x-close", type: "button", text: "✕", onclick: closeModal }));
      body.appendChild(el("h2", { text: "Agent Access (MCP)" }));
      body.appendChild(el("p", { class: "h3x-warn", text: `Could not read the MCP information: ${error.message}` }));
    }
  }

  function init() {
    backdrop = el("div", { class: "h3x-backdrop", hidden: "hidden" });
    body = el("div", { class: "h3x-modal" });
    backdrop.appendChild(body);
    backdrop.addEventListener("click", (event) => { if (event.target === backdrop) closeModal(); });
    document.addEventListener("keydown", (event) => { if (event.key === "Escape" && !backdrop.hidden) closeModal(); });

    const fab = el("div", { class: "h3x-fab" }, [
      el("button", { type: "button", text: "Auto-Tune", onclick: openAutoTune }),
      el("button", { type: "button", text: "Agent Access", onclick: openAgentAccess }),
    ]);
    document.body.append(backdrop, fab);
  }

  window.H3AutoTune = { open: openAutoTune, agentAccess: openAgentAccess, applyToScene };

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", init);
  } else {
    init();
  }
})();
