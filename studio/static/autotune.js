/* Auto-Tune and Agent Access panels.
 *
 * Self-contained on purpose: it adds two floating buttons and one modal,
 * and never touches the existing Studio scripts, so a change here cannot
 * break the Scene, Director or Music workspaces. Text comes from the shared
 * i18n dictionary, with an English fallback when a key is missing.
 */
(() => {
  "use strict";

  const state = { goal: "balanced", mode: "t2v", recommendation: null, open: null };

  const tr = (key, fallback, vars) => {
    let raw = fallback;
    if (typeof window.t === "function") {
      const value = window.t(key);
      if (typeof value === "string" && value !== key) raw = value;
    }
    if (!vars) return raw;
    return Object.entries(vars).reduce((text, [name, value]) => text.replace(`{${name}}`, value), raw);
  };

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
  let autoTuneButton;
  let agentButton;

  function openModal(title) {
    body.innerHTML = "";
    body.appendChild(el("button", {
      class: "h3x-close",
      type: "button",
      text: "✕",
      title: tr("panel.close", "Close"),
      onclick: closeModal,
    }));
    body.appendChild(el("h2", { text: title }));
    backdrop.hidden = false;
  }

  function closeModal() {
    backdrop.hidden = true;
    body.innerHTML = "";
    state.open = null;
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
    const notDetected = tr("autotune.notDetected", "not detected");
    const list = el("ul");
    list.append(
      el("li", { text: `${tr("autotune.gpu", "GPU")}: ${hardware.gpu_name || notDetected}` }),
      el("li", { text: `${tr("autotune.vram", "VRAM")}: ${hardware.vram_total_gb ?? "?"} GB · ${tr("autotune.ram", "RAM")}: ${hardware.ram_total_gb ?? "?"} GB` }),
      el("li", { text: `${tr("autotune.tier", "Tier")}: ${recommendation.tier} · ${tr("autotune.goal", "Goal")}: ${recommendation.goal}` }),
    );

    body.append(
      el("div", { class: "h3x-row" }, [list]),
      el("pre", { text: JSON.stringify(settings, null, 2) }),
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
      text: tr("autotune.apply", "Apply to Scene"),
      onclick: () => {
        const applied = applyToScene(settings);
        status.textContent = applied.length
          ? tr("autotune.applied", "Applied: {fields}", { fields: applied.join(", ") })
          : tr("autotune.applyMissing", "Scene controls were not found on this page; copy the values manually.");
      },
    });
    body.append(el("div", { class: "h3x-row" }, [apply, status]));
  }

  async function loadRecommendation() {
    try {
      const recommendation = await api("POST", "/api/autotune/recommend", { goal: state.goal, mode: state.mode });
      renderRecommendation(recommendation);
    } catch (error) {
      body.appendChild(el("p", {
        class: "h3x-warn",
        text: tr("autotune.failed", "Auto-Tune failed: {error}", { error: error.message }),
      }));
    }
  }

  function openAutoTune() {
    state.open = openAutoTune;
    openModal(tr("autotune.title", "Auto-Tune"));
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
      el("label", { text: tr("autotune.goal", "Goal") }), goal,
      el("label", { text: tr("autotune.mode", "Mode") }), mode,
    ]));
    body.appendChild(el("p", { text: tr("autotune.reading", "Reading this machine…") }));
    loadRecommendation();
  }

  // ------------------------------------------------------------ agent access

  async function openAgentAccess() {
    state.open = openAgentAccess;
    openModal(tr("agent.title", "Agent Access (MCP)"));
    body.appendChild(el("p", { text: tr("agent.loading", "Loading…") }));
    try {
      const info = await api("GET", "/api/agent-access/info");
      openModal(tr("agent.title", "Agent Access (MCP)"));
      body.appendChild(el("p", { text: tr("agent.intro", "An AI agent can drive this Studio through a local MCP server. Start it from the studio folder:") }));
      body.appendChild(el("pre", { text: `${info.command}\n# H3_STUDIO_URL=${(info.env || {}).H3_STUDIO_URL || ""}` }));
      const list = el("ul");
      (info.tools || []).forEach((tool) => {
        list.appendChild(el("li", { text: `${tool.name} — ${tool.description}` }));
      });
      body.append(
        el("p", { text: tr("agent.protocol", "Protocol {version}. Available tools:", { version: info.protocol_version }) }),
        list,
      );
    } catch (error) {
      openModal(tr("agent.title", "Agent Access (MCP)"));
      body.appendChild(el("p", {
        class: "h3x-warn",
        text: tr("agent.failed", "Could not read the MCP information: {error}", { error: error.message }),
      }));
    }
  }

  function paintButtons() {
    autoTuneButton.textContent = tr("autotune.button", "Auto-Tune");
    agentButton.textContent = tr("agent.button", "Agent Access");
  }

  function init() {
    backdrop = el("div", { class: "h3x-backdrop", hidden: "hidden" });
    body = el("div", { class: "h3x-modal" });
    backdrop.appendChild(body);
    backdrop.addEventListener("click", (event) => { if (event.target === backdrop) closeModal(); });
    document.addEventListener("keydown", (event) => { if (event.key === "Escape" && !backdrop.hidden) closeModal(); });

    autoTuneButton = el("button", { type: "button", class: "btn-secondary", text: "Auto-Tune", onclick: openAutoTune });
    agentButton = el("button", { type: "button", class: "btn-secondary", text: "Agent Access", onclick: openAgentAccess });
    paintButtons();
    document.body.append(backdrop);
    const settingsSlot = document.getElementById("h3x-settings-actions");
    if (settingsSlot) {
      settingsSlot.append(autoTuneButton, agentButton);
    }

    const maxShotsInput = document.getElementById("settings-cinema-max-shots");
    const maxShotsSave = document.getElementById("btn-save-cinema-max-shots");
    const maxShotsStatus = document.getElementById("cinema-max-shots-status");
    if (maxShotsInput && maxShotsSave) {
      fetch("/api/cinema/settings")
        .then((r) => (r.ok ? r.json() : null))
        .then((data) => {
          if (data && Number.isFinite(Number(data.max_shots))) {
            maxShotsInput.value = String(data.max_shots);
          }
        })
        .catch(() => {});
      maxShotsSave.addEventListener("click", async () => {
        const val = Math.max(1, Math.min(2000, parseInt(maxShotsInput.value, 10) || 500));
        maxShotsInput.value = String(val);
        if (maxShotsStatus) maxShotsStatus.textContent = "Saving…";
        try {
          const r = await fetch("/api/cinema/settings", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ max_shots: val }),
          });
          if (!r.ok) throw new Error(`HTTP ${r.status}`);
          const data = await r.json();
          maxShotsInput.value = String(data.max_shots);
          if (maxShotsStatus) maxShotsStatus.textContent = `Saved (${data.max_shots})`;
        } catch (err) {
          if (maxShotsStatus) maxShotsStatus.textContent = `Error: ${err.message}`;
        }
      });
    }
  }

  window.H3AutoTune = { open: openAutoTune, agentAccess: openAgentAccess, applyToScene };

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", init);
  } else {
    init();
  }
})();
