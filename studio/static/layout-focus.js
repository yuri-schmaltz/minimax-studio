/* Layout "Foco" (Proposta A): gaveta "Avançado", faixa de fila, pílula de sistema e rail.
   Não altera nenhum controle existente: apenas mostra/esconde e reflete estados. */
(() => {
  const $ = (id) => document.getElementById(id);
  const main = $("view-studio");
  if (!main) return;

  const tr = (key, fallback) => {
    const value = typeof window.t === "function" ? window.t(key) : key;
    return value && value !== key ? value : fallback;
  };

  /* ------------------------------ gaveta ------------------------------ */
  const ADV_KEY = "h3.advDrawerOpen";
  const drawer = $("adv-drawer");
  const btnOpen = $("btn-adv-open");
  const btnClose = $("btn-adv-close");
  const railAdv = $("rail-adv");
  const railLora = $("rail-lora");
  const loraZone = main.querySelector(".zone-lora");

  function setAdv(open, focusEl) {
    main.classList.toggle("adv-open", open);
    if (drawer) drawer.setAttribute("aria-hidden", open ? "false" : "true");
    if (btnOpen) btnOpen.setAttribute("aria-expanded", open ? "true" : "false");
    if (railAdv) railAdv.classList.toggle("on", open);
    try { localStorage.setItem(ADV_KEY, open ? "1" : "0"); } catch {}
    if (open && focusEl) {
      const body = drawer?.querySelector(".adv-body");
      if (body) body.scrollTop = Math.max(0, focusEl.offsetTop - body.offsetTop - 8);
    }
  }
  const advIsOpen = () => main.classList.contains("adv-open");

  btnOpen?.addEventListener("click", () => setAdv(!advIsOpen()));
  btnClose?.addEventListener("click", () => setAdv(false));
  railAdv?.addEventListener("click", () => setAdv(!advIsOpen()));
  railLora?.addEventListener("click", () => setAdv(true, loraZone));
  document.addEventListener("keydown", (event) => {
    if (event.key === "Escape" && advIsOpen()) setAdv(false);
  });
  try {
    if (localStorage.getItem(ADV_KEY) === "1") setAdv(true);
  } catch {}

  /* ------------------- resumo do estado do avançado ------------------- */
  const summary = $("adv-summary");
  function updateAdvSummary() {
    if (!summary) return;
    const checks = $("lora-check-list");
    const selected = checks
      ? [...checks.querySelectorAll('input[type="checkbox"]:checked')]
      : [];
    if (selected.length === 1) {
      const label = selected[0].getAttribute("aria-label") || "";
      summary.textContent = label || tr("adv.loraActive", "LoRA active");
    } else if (selected.length > 1) {
      summary.textContent = tr("adv.loraCount", "{n} LoRAs").replace("{n}", String(selected.length));
    } else {
      summary.textContent = tr("adv.loraNone", "No LoRA");
    }
  }
  const loraList = $("lora-check-list");
  if (loraList) {
    new MutationObserver(updateAdvSummary).observe(loraList, {
      subtree: true, childList: true, attributes: true, attributeFilter: ["checked"],
    });
    loraList.addEventListener("change", () => setTimeout(updateAdvSummary, 0));
  }
  updateAdvSummary();

  /* --------------------------- faixa da fila --------------------------- */
  const prodZone = main.querySelector(".zone-prod");
  const stripCount = $("prod-strip-count");
  const stripState = $("prod-strip-state");
  const stripProgress = $("prod-strip-progress");
  const stripFill = $("prod-strip-fill");
  const btnProd = $("btn-prod-toggle");
  const PROD_KEY = "h3.prodExpanded";

  function updateStrip() {
    const list = $("job-list");
    const items = list ? [...list.querySelectorAll("li")] : [];
    const active = items.filter((li) => li.classList.contains("job-state-running") || li.classList.contains("job-state-queued"));
    if (stripCount) {
      stripCount.textContent = String(active.length || items.length);
      stripCount.classList.toggle("has-jobs", active.length > 0);
    }
    const wrap = $("progress-wrap");
    const running = active.some((li) => li.classList.contains("job-state-running")) && wrap && !wrap.classList.contains("hidden");
    if (stripProgress) stripProgress.hidden = !running;
    if (running && stripFill) {
      const pct = parseInt(($("progress-pct")?.textContent || "0").replace(/[^\d]/g, ""), 10);
      stripFill.style.width = `${Number.isFinite(pct) ? pct : 0}%`;
    }
    if (stripState) stripState.textContent = ($("prod-text")?.textContent || "").trim();
  }

  function setProdExpanded(expanded) {
    if (!prodZone) return;
    prodZone.classList.toggle("prod-expanded", expanded);
    if (btnProd) {
      btnProd.setAttribute("aria-expanded", expanded ? "true" : "false");
      btnProd.textContent = expanded ? tr("prod.collapse", "Collapse") : tr("prod.expand", "Expand");
    }
    try { localStorage.setItem(PROD_KEY, expanded ? "1" : "0"); } catch {}
  }

  btnProd?.addEventListener("click", () => setProdExpanded(!prodZone?.classList.contains("prod-expanded")));
  $("rail-queue")?.addEventListener("click", () => setProdExpanded(!prodZone?.classList.contains("prod-expanded")));
  setProdExpanded(false);

  const jobList = $("job-list");
  if (jobList) new MutationObserver(updateStrip).observe(jobList, { childList: true, subtree: true, attributes: true });
  for (const id of ["prod-text", "progress-pct", "progress-wrap"]) {
    const el = $(id);
    if (el) new MutationObserver(updateStrip).observe(el, { childList: true, characterData: true, subtree: true, attributes: true });
  }
  updateStrip();

  /* ------------------------- atalhos do rail ------------------------- */
  $("rail-gallery")?.addEventListener("click", () => $("btn-gallery")?.click());
  $("rail-guide")?.addEventListener("click", () => $("btn-workflow-guide")?.click());

  /* ------------------------ pílula de sistema ------------------------ */
  const sysInline = $("sys-inline");
  function updateSysInline() {
    if (!sysInline) return;
    const gpu = ($("sys-gpu")?.textContent || "").trim();
    const vram = ($("sys-vram")?.textContent || "").trim();
    const util = (gpu.match(/(\d+)\s*%/) || [])[1];
    const parts = [];
    if (vram && vram !== "—") parts.push(`VRAM ${vram}`);
    if (util) parts.push(`GPU ${util}%`);
    sysInline.textContent = parts.join(" · ");
    sysInline.closest(".sys-toggle")?.classList.toggle("has-inline", parts.length > 0);
  }
  for (const id of ["sys-gpu", "sys-vram"]) {
    const el = $(id);
    if (el) new MutationObserver(updateSysInline).observe(el, { childList: true, characterData: true, subtree: true });
  }
  updateSysInline();

  /* ----------------- textos traduzidos após o i18n ----------------- */
  document.addEventListener("h3-lang", () => {
    updateAdvSummary();
    setProdExpanded(!!prodZone?.classList.contains("prod-expanded"));
  });
})();
