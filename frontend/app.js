/* Beam Studio — Interactive Frontend Application */
(() => {
  "use strict";

  const STORAGE_KEY = "beam_studio_state_v1";
  const THEME_KEY = "beam_studio_theme_v1";

  const SHAPE_FIELDS = {
    rectangle: [
      { key: "width", label: "Width", unit: "small" },
      { key: "height", label: "Height", unit: "small" },
    ],
    circle: [{ key: "diameter", label: "Diameter", unit: "small" }],
    hollow_pipe: [
      { key: "outer_diameter", label: "Outer Diameter", unit: "small" },
      { key: "inner_diameter", label: "Inner Diameter", unit: "small" },
    ],
    ibeam: [
      { key: "flange_width", label: "Flange Width", unit: "small" },
      { key: "total_height", label: "Total Height", unit: "small" },
      { key: "flange_thickness", label: "Flange Thick.", unit: "small" },
      { key: "web_thickness", label: "Web Thick.", unit: "small" },
    ],
    custom: [
      { key: "I", label: "Inertia, I", unit: "inertia" },
      { key: "c", label: "Extreme Fiber, c", unit: "small" },
      { key: "Q", label: "First Moment, Q", unit: "first_moment" },
      { key: "b", label: "NA Width, b", unit: "small" },
    ],
  };

  function defaultState() {
    return {
      unit_system: "metric_kn",
      length: 10,
      rigidity: {
        mode: "separate",
        constant_ei: 213333.33,
        E: 200,
        shape: "rectangle",
        shape_params: { width: 200, height: 400, diameter: 300, outer_diameter: 300, inner_diameter: 240, flange_width: 200, total_height: 400, flange_thickness: 15, web_thickness: 10, I: 1e9, c: 200, Q: 4e6, b: 200 },
        zoned_type: "multiplier",
        zones: [
          { start: 0, end: 5, value: 1 },
          { start: 5, end: 10, value: 2 },
        ],
      },
      supports: [
        { type: "pin", x: 0, k: 5000, settlement: 0 },
        { type: "roller", x: 10, k: 5000, settlement: 0 },
      ],
      enable_settlement: false,
      loads: [
        { type: "udl", mag: 100, end_mag: 0, start: 0, end: 10, apply_to: "auto" },
        { type: "point", mag: 50, end_mag: 0, start: 3, end: null, apply_to: "auto" },
      ],
    };
  }

  let unitsMap = {};
  let state = defaultState();
  let uiPrefs = {
    fbdLabelMode: "numeric", // "numeric" | "letter"
    activeTab: "diagrams",
    decimals: 3,
    peakLabels: true,
    flipSfd: false,
    flipBmd: false,
    interactiveCharts: false,
    eqUseFractions: true,
    defMethod: "macaulay",
    practiceDifficulty: "easy",
    defTargetX: 4.85,
    vwQty: "deflection",
    inTermsOfEI: false,
    autoSolve: true,
  };
  let lastSolved = null;
  let validateTimer = null;
  let autoSolveTimer = null;

  // Helpers
  const $ = (id) => document.getElementById(id);

  function fmt(val, dec = uiPrefs.decimals) {
    if (val === null || val === undefined || Number.isNaN(val)) return "—";
    if (Math.abs(val) < 1e-11) return "0";
    if (Math.abs(val) >= 1e6 || (Math.abs(val) > 0 && Math.abs(val) < 1e-3)) {
      return Number(val).toExponential(Math.min(dec, 4));
    }
    return Number(Number(val).toFixed(dec)).toString();
  }

  function showToast(msg) {
    const t = $("toast");
    t.textContent = msg;
    t.classList.remove("hidden");
    clearTimeout(t._tid);
    t._tid = setTimeout(() => t.classList.add("hidden"), 2800);
  }

  function activeUnits() {
    return unitsMap[state.unit_system] || {
      length: "m", small_length: "mm", small_per_length: 1000, force: "kN",
      distributed: "kN/m", moment: "kN·m", spring_k: "kN/m", modulus: "GPa",
      inertia: "mm⁴", first_moment: "mm³", ei: "kN·m²", stress: "MPa",
    };
  }

  function computeLocalEI() {
    const rig = state.rigidity;
    if (rig.mode === "constant") return Number(rig.constant_ei) || 0;
    if (rig.mode === "zoned") return null;
    const p = rig.shape_params || {};
    let I = 0;
    if (rig.shape === "rectangle") I = ((p.width || 0) * Math.pow(p.height || 0, 3)) / 12;
    else if (rig.shape === "circle") I = (Math.PI * Math.pow(p.diameter || 0, 4)) / 64;
    else if (rig.shape === "hollow_pipe") I = (Math.PI * (Math.pow(p.outer_diameter || 0, 4) - Math.pow(p.inner_diameter || 0, 4))) / 64;
    else if (rig.shape === "ibeam") {
      const bf = p.flange_width || 0, h = p.total_height || 0, tf = p.flange_thickness || 0, tw = p.web_thickness || 0;
      const hw = Math.max(0, h - 2 * tf);
      I = (bf * Math.pow(h, 3) - (bf - tw) * Math.pow(hw, 3)) / 12;
    } else if (rig.shape === "custom") I = p.I || 0;

    const factorMap = { metric_kn: 1e-6, metric_n: 1e-3, us_kip: 1 / 144, us_lb: 1 / 144 };
    return (Number(rig.E) || 0) * I * (factorMap[state.unit_system] || 1e-6);
  }

  function saveLocal() {
    try {
      localStorage.setItem(STORAGE_KEY, JSON.stringify(state));
    } catch (_) {}
  }

  function loadInitialState() {
    const params = new URLSearchParams(window.location.search);
    const encoded = params.get("beam");
    if (encoded) {
      try {
        const parsed = JSON.parse(decodeURIComponent(escape(atob(encoded))));
        state = Object.assign(defaultState(), parsed);
        showToast("Loaded shared beam configuration.");
        return;
      } catch (_) {}
    }
    try {
      const saved = localStorage.getItem(STORAGE_KEY);
      if (saved) state = Object.assign(defaultState(), JSON.parse(saved));
    } catch (_) {}
  }

  function applyTheme(theme) {
    document.documentElement.setAttribute("data-theme", theme);
    $("btn-theme").textContent = theme === "dark" ? "☀️" : "🌙";
    localStorage.setItem(THEME_KEY, theme);
    if (lastSolved && uiPrefs.activeTab === "diagrams") renderDiagramsTab();
  }

  function markDirty() {
    saveLocal();
    updateSummaryKPIs();
    renderLiveFBD();
    scheduleValidate();
    if (lastSolved) {
      $("stale-indicator").textContent = uiPrefs.autoSolve ? "Updating…" : "Inputs changed — press Solve Beam";
      $("stale-indicator").classList.remove("hidden");
    }
  }

  function updateUnitLabels() {
    const u = activeUnits();
    document.querySelectorAll("[data-unit]").forEach((el) => {
      const key = el.getAttribute("data-unit");
      if (u[key]) el.textContent = u[key];
    });
  }

  function updateSummaryKPIs() {
    const u = activeUnits();
    $("kpi-span").textContent = `${fmt(state.length, 3)} ${u.length}`;
    const ei = computeLocalEI();
    if (ei === null) {
      $("kpi-ei").textContent = state.rigidity.zoned_type === "multiplier" ? "Zoned (Rel. EI)" : "Zoned (Exact I)";
    } else {
      $("kpi-ei").textContent = `${Number(ei).toLocaleString(undefined, { maximumFractionDigits: 2 })} ${u.ei}`;
    }
  }

  // Render Sidebar Shape Params & Zones
  function renderShapeParams() {
    const u = activeUnits();
    const container = $("shape-params-container");
    const fields = SHAPE_FIELDS[state.rigidity.shape] || [];
    container.innerHTML = "";
    fields.forEach((f) => {
      const wrap = document.createElement("div");
      const unitLbl = f.unit === "small" ? u.small_length : u[f.unit];
      wrap.innerHTML = `<label class="field-label">${f.label} (${unitLbl})</label>`;
      const inp = document.createElement("input");
      inp.type = "number";
      inp.step = "any";
      inp.className = "input-control mono";
      inp.value = state.rigidity.shape_params[f.key] ?? "";
      inp.addEventListener("input", () => {
        state.rigidity.shape_params[f.key] = parseFloat(inp.value);
        markDirty();
      });
      wrap.appendChild(inp);
      container.appendChild(wrap);
    });
  }

  function renderZonesTable() {
    const u = activeUnits();
    const wrap = $("zones-table-wrap");
    const isExact = state.rigidity.zoned_type === "exact_inertia";
    $("zoned-e-wrap").classList.toggle("hidden", !isExact);
    $("zoned-note").textContent = isExact
      ? `Specify exact Inertia (${u.inertia}) per zone spanning 0 → ${state.length} ${u.length}.`
      : `Results expressed relative to base EI = 1.0 (zones must span 0 → ${state.length} ${u.length}).`;

    let html = `<table class="editor-table"><thead><tr><th>Start</th><th>End</th><th>${isExact ? `I (${u.inertia})` : "Mult"}</th><th></th></tr></thead><tbody>`;
    state.rigidity.zones.forEach((z, idx) => {
      html += `<tr>
        <td><input data-zidx="${idx}" data-zfield="start" class="input-control mono zone-inp" type="number" step="any" value="${z.start ?? ""}"></td>
        <td><input data-zidx="${idx}" data-zfield="end" class="input-control mono zone-inp" type="number" step="any" value="${z.end ?? ""}"></td>
        <td><input data-zidx="${idx}" data-zfield="value" class="input-control mono zone-inp" type="number" step="any" value="${z.value ?? ""}"></td>
        <td><button data-zdel="${idx}" class="remove-btn" type="button" title="Remove zone">×</button></td>
      </tr>`;
    });
    html += `</tbody></table>`;
    wrap.innerHTML = html;

    wrap.querySelectorAll(".zone-inp").forEach((inp) => {
      inp.addEventListener("input", () => {
        const idx = Number(inp.dataset.zidx);
        const f = inp.dataset.zfield;
        state.rigidity.zones[idx][f] = parseFloat(inp.value);
        markDirty();
      });
    });
    wrap.querySelectorAll("[data-zdel]").forEach((btn) => {
      btn.addEventListener("click", () => {
        if (state.rigidity.zones.length <= 1) return showToast("At least one zone is required.");
        state.rigidity.zones.splice(Number(btn.dataset.zdel), 1);
        renderZonesTable();
        markDirty();
      });
    });
  }

  function syncRigidityUI() {
    const mode = state.rigidity.mode;
    document.querySelectorAll('input[name="rigidity-mode"]').forEach((r) => {
      r.checked = r.value === mode;
    });
    $("rigidity-separate-fields").classList.toggle("hidden", mode !== "separate");
    $("rigidity-constant-fields").classList.toggle("hidden", mode !== "constant");
    $("rigidity-zoned-fields").classList.toggle("hidden", mode !== "zoned");
    $("input-E").value = state.rigidity.E;
    $("select-shape").value = state.rigidity.shape;
    $("input-constant-ei").value = state.rigidity.constant_ei;
    $("select-zoned-type").value = state.rigidity.zoned_type;
    $("input-zoned-E").value = state.rigidity.E;
    renderShapeParams();
    renderZonesTable();
  }

  // Render Table 1: Supports
  function renderSupportsTable() {
    const u = activeUnits();
    const hasSpring = state.supports.some((s) => s.type === "spring");
    const showSettle = state.enable_settlement;

    const headRow = $("supports-thead-row");
    headRow.innerHTML = `
      <th>Type</th>
      <th>Location (${u.length})</th>
      ${hasSpring ? `<th>Stiffness k (${u.spring_k})</th>` : ""}
      ${showSettle ? `<th>Settlement ${u.length} (↓+)</th>` : ""}
      <th style="width:38px"></th>
    `;

    const tbody = $("supports-tbody");
    tbody.innerHTML = "";
    state.supports.forEach((sup, idx) => {
      const tr = document.createElement("tr");

      // Type select
      const tdType = document.createElement("td");
      tdType.innerHTML = `
        <select class="input-control sup-type">
          <option value="pin" ${sup.type === "pin" ? "selected" : ""}>Pin</option>
          <option value="roller" ${sup.type === "roller" ? "selected" : ""}>Roller</option>
          <option value="fixed" ${sup.type === "fixed" ? "selected" : ""}>Fixed</option>
          <option value="hinge" ${sup.type === "hinge" ? "selected" : ""}>Internal Hinge</option>
          <option value="spring" ${sup.type === "spring" ? "selected" : ""}>Spring</option>
        </select>
      `;
      tdType.querySelector("select").addEventListener("change", (e) => {
        sup.type = e.target.value;
        if (sup.type === "spring" && (!sup.k || Number.isNaN(sup.k))) sup.k = 5000;
        renderSupportsTable();
        renderLoadsTable(); // Hinge placement affects Moment Apply To
        markDirty();
      });
      tr.appendChild(tdType);

      // Location
      const tdLoc = document.createElement("td");
      const xValid = Number.isFinite(sup.x) && sup.x >= 0 && sup.x <= state.length;
      tdLoc.innerHTML = `<input class="input-control mono ${xValid ? "" : "invalid"}" type="number" step="any" value="${Number.isFinite(sup.x) ? sup.x : ""}">`
        + (xValid ? "" : `<div class="cell-error">Required in [0, ${state.length}]</div>`);
      tdLoc.querySelector("input").addEventListener("input", (e) => {
        sup.x = parseFloat(e.target.value);
        renderLoadsTable();
        markDirty();
      });
      tr.appendChild(tdLoc);

      // Spring stiffness
      if (hasSpring) {
        const tdK = document.createElement("td");
        if (sup.type === "spring") {
          const kValid = Number.isFinite(sup.k) && sup.k > 0;
          tdK.innerHTML = `<input class="input-control mono ${kValid ? "" : "invalid"}" type="number" step="any" value="${Number.isFinite(sup.k) ? sup.k : ""}">`
            + (kValid ? "" : `<div class="cell-error">Positive k required</div>`);
          tdK.querySelector("input").addEventListener("input", (e) => {
            sup.k = parseFloat(e.target.value);
            markDirty();
          });
        } else {
          tdK.innerHTML = `<span class="helper-note">—</span>`;
        }
        tr.appendChild(tdK);
      }

      // Settlement
      if (showSettle) {
        const tdS = document.createElement("td");
        if (sup.type === "hinge") {
          tdS.innerHTML = `<span class="helper-note">—</span>`;
        } else {
          tdS.innerHTML = `
            <div class="cell-input-group">
              <button class="sign-btn" type="button" title="Flip sign">±</button>
              <input class="input-control mono" type="number" step="any" value="${Number.isFinite(sup.settlement) ? sup.settlement : 0}">
            </div>`;
          tdS.querySelector(".sign-btn").addEventListener("click", () => {
            sup.settlement = -(sup.settlement || 0);
            renderSupportsTable();
            markDirty();
          });
          tdS.querySelector("input").addEventListener("input", (e) => {
            sup.settlement = parseFloat(e.target.value) || 0;
            markDirty();
          });
        }
        tr.appendChild(tdS);
      }

      // Remove
      const tdRm = document.createElement("td");
      tdRm.innerHTML = `<button class="remove-btn" type="button" title="Remove support">×</button>`;
      tdRm.querySelector("button").addEventListener("click", () => {
        state.supports.splice(idx, 1);
        renderSupportsTable();
        renderLoadsTable();
        markDirty();
      });
      tr.appendChild(tdRm);

      tbody.appendChild(tr);
    });
  }

  function hasHingeAt(x) {
    if (!Number.isFinite(x)) return false;
    return state.supports.some((s) => s.type === "hinge" && Math.abs(s.x - x) < 1e-7);
  }

  // Render Table 2: Applied Loads
  function renderLoadsTable() {
    const u = activeUnits();
    const showApplyTo = state.loads.some((ld) => ld.type === "moment" && hasHingeAt(ld.start));

    const headRow = $("loads-thead-row");
    headRow.innerHTML = `
      <th>Type</th>
      <th>Start Mag</th>
      <th>End Mag</th>
      <th>Start (${u.length})</th>
      <th>End (${u.length})</th>
      ${showApplyTo ? `<th>Apply To (Hinge)</th>` : ""}
      <th style="width:38px"></th>
    `;

    const tbody = $("loads-tbody");
    tbody.innerHTML = "";
    state.loads.forEach((ld, idx) => {
      const tr = document.createElement("tr");
      const isDist = ld.type === "udl" || ld.type === "uvl";
      const isUvl = ld.type === "uvl";

      // Type
      const tdType = document.createElement("td");
      tdType.innerHTML = `
        <select class="input-control">
          <option value="point" ${ld.type === "point" ? "selected" : ""}>Point Load (P)</option>
          <option value="udl" ${ld.type === "udl" ? "selected" : ""}>Uniform (UDL)</option>
          <option value="uvl" ${ld.type === "uvl" ? "selected" : ""}>Varying (UVL)</option>
          <option value="moment" ${ld.type === "moment" ? "selected" : ""}>Moment (M)</option>
        </select>
      `;
      tdType.querySelector("select").addEventListener("change", (e) => {
        ld.type = e.target.value;
        if ((ld.type === "udl" || ld.type === "uvl") && (!Number.isFinite(ld.end) || ld.end <= ld.start)) {
          ld.end = state.length;
        }
        if (ld.type === "uvl" && !Number.isFinite(ld.end_mag)) {
          ld.end_mag = ld.mag || 50;
        }
        renderLoadsTable();
        markDirty();
      });
      tr.appendChild(tdType);

      // Start Mag
      const tdMag1 = document.createElement("td");
      const m1Ok = Number.isFinite(ld.mag);
      tdMag1.innerHTML = `
        <div class="cell-input-group">
          <button class="sign-btn" type="button" title="Flip sign">±</button>
          <input class="input-control mono ${m1Ok ? "" : "invalid"}" type="number" step="any" value="${m1Ok ? ld.mag : ""}">
        </div>`;
      tdMag1.querySelector(".sign-btn").addEventListener("click", () => {
        ld.mag = -(ld.mag || 0);
        renderLoadsTable();
        markDirty();
      });
      tdMag1.querySelector("input").addEventListener("input", (e) => {
        ld.mag = parseFloat(e.target.value);
        markDirty();
      });
      tr.appendChild(tdMag1);

      // End Mag
      const tdMag2 = document.createElement("td");
      if (isUvl) {
        const m2Ok = Number.isFinite(ld.end_mag);
        tdMag2.innerHTML = `
          <div class="cell-input-group">
            <button class="sign-btn" type="button" title="Flip sign">±</button>
            <input class="input-control mono ${m2Ok ? "" : "invalid"}" type="number" step="any" value="${m2Ok ? ld.end_mag : ""}">
          </div>`;
        tdMag2.querySelector(".sign-btn").addEventListener("click", () => {
          ld.end_mag = -(ld.end_mag || 0);
          renderLoadsTable();
          markDirty();
        });
        tdMag2.querySelector("input").addEventListener("input", (e) => {
          ld.end_mag = parseFloat(e.target.value);
          markDirty();
        });
      } else {
        tdMag2.innerHTML = `<input class="input-control mono" disabled value="—" />`;
      }
      tr.appendChild(tdMag2);

      // Start Pos
      const tdStart = document.createElement("td");
      const sOk = Number.isFinite(ld.start) && ld.start >= 0 && ld.start <= state.length;
      tdStart.innerHTML = `<input class="input-control mono ${sOk ? "" : "invalid"}" type="number" step="any" value="${Number.isFinite(ld.start) ? ld.start : ""}">`;
      tdStart.querySelector("input").addEventListener("input", (e) => {
        ld.start = parseFloat(e.target.value);
        if (ld.type === "moment") renderLoadsTable();
        markDirty();
      });
      tr.appendChild(tdStart);

      // End Pos
      const tdEnd = document.createElement("td");
      if (isDist) {
        const eOk = Number.isFinite(ld.end) && ld.end > ld.start && ld.end <= state.length;
        tdEnd.innerHTML = `<input class="input-control mono ${eOk ? "" : "invalid"}" type="number" step="any" value="${Number.isFinite(ld.end) ? ld.end : ""}">`;
        tdEnd.querySelector("input").addEventListener("input", (e) => {
          ld.end = parseFloat(e.target.value);
          markDirty();
        });
      } else {
        tdEnd.innerHTML = `<input class="input-control mono" disabled value="—" />`;
      }
      tr.appendChild(tdEnd);

      // Apply To (Hinge disambiguation)
      if (showApplyTo) {
        const tdApp = document.createElement("td");
        if (ld.type === "moment" && hasHingeAt(ld.start)) {
          tdApp.innerHTML = `
            <select class="input-control">
              <option value="right" ${ld.apply_to === "right" || ld.apply_to === "auto" ? "selected" : ""}>Right</option>
              <option value="left" ${ld.apply_to === "left" ? "selected" : ""}>Left</option>
            </select>`;
          tdApp.querySelector("select").addEventListener("change", (e) => {
            ld.apply_to = e.target.value;
            markDirty();
          });
        } else {
          tdApp.innerHTML = `<span class="helper-note">—</span>`;
        }
        tr.appendChild(tdApp);
      }

      // Remove
      const tdRm = document.createElement("td");
      tdRm.innerHTML = `<button class="remove-btn" type="button" title="Remove load">×</button>`;
      tdRm.querySelector("button").addEventListener("click", () => {
        state.loads.splice(idx, 1);
        renderLoadsTable();
        markDirty();
      });
      tr.appendChild(tdRm);

      tbody.appendChild(tr);
    });
  }

  // -------------------------------------------------------------------------
  // Live SVG Free-Body Diagram Renderer
  // -------------------------------------------------------------------------
  function renderLiveFBD(solvedReactions = null, targetContainerId = "live-fbd-container") {
    const container = $(targetContainerId);
    const u = activeUnits();
    const L = Math.max(0.01, Number(state.length) || 10);
    const W = 860;
    const H = 260;
    const padL = 74;
    const padR = 74;
    const spanPx = W - padL - padR;
    const beamY = 148;
    const mapX = (x) => padL + (Math.max(0, Math.min(L, x)) / L) * spanPx;

    let svg = `<svg class="fbd-svg" viewBox="0 0 ${W} ${H}" xmlns="http://www.w3.org/2000/svg">
      <defs>
        <marker id="arrow-orange-${targetContainerId}" viewBox="0 0 10 10" refX="8" refY="5" markerWidth="6" markerHeight="6" orient="auto-start-reverse">
          <path d="M 0 1 L 10 5 L 0 9 z" fill="var(--amber)"/>
        </marker>
        <marker id="arrow-slate-${targetContainerId}" viewBox="0 0 10 10" refX="8" refY="5" markerWidth="5" markerHeight="5" orient="auto-start-reverse">
          <path d="M 0 1 L 10 5 L 0 9 z" fill="var(--text)"/>
        </marker>
        <marker id="arrow-purple-${targetContainerId}" viewBox="0 0 10 10" refX="8" refY="5" markerWidth="6" markerHeight="6" orient="auto-start-reverse">
          <path d="M 0 1 L 10 5 L 0 9 z" fill="var(--purple)"/>
        </marker>
        <marker id="arrow-teal-${targetContainerId}" viewBox="0 0 10 10" refX="8" refY="5" markerWidth="6" markerHeight="6" orient="auto-start-reverse">
          <path d="M 0 1 L 10 5 L 0 9 z" fill="var(--accent)"/>
        </marker>
        <pattern id="hatch-${targetContainerId}" width="6" height="6" patternTransform="rotate(45 0 0)" patternUnits="userSpaceOnUse">
          <line x1="0" y1="0" x2="0" y2="6" stroke="var(--text-muted)" stroke-width="1.3" />
        </pattern>
      </defs>`;

    // Draw beam segments (thickness scaled if zoned EI)
    if (state.rigidity.mode === "zoned" && state.rigidity.zones.length) {
      const vals = state.rigidity.zones.map((z) => Number(z.value) || 1);
      const minV = Math.min(...vals);
      state.rigidity.zones.forEach((z) => {
        if (!Number.isFinite(z.start) || !Number.isFinite(z.end) || z.end <= z.start) return;
        const x1 = mapX(z.start), x2 = mapX(z.end);
        const ratio = Math.min(2.5, Math.max(0.7, Math.pow((Number(z.value) || minV) / minV, 0.35)));
        const bh = 8 * ratio;
        svg += `<rect x="${x1}" y="${beamY - bh / 2}" width="${x2 - x1}" height="${bh}" rx="1.5" fill="var(--text)" />`;
      });
    } else {
      svg += `<rect x="${padL}" y="${beamY - 4}" width="${spanPx}" height="8" rx="2" fill="var(--text)" />`;
    }

    // Draw distributed loads (UDL & UVL)
    const allMags = state.loads.flatMap((ld) => [Math.abs(ld.mag || 0), Math.abs(ld.end_mag || 0)]).filter((v) => v > 0);
    const maxW = Math.max(1, ...allMags);
    state.loads.forEach((ld) => {
      if (ld.type !== "udl" && ld.type !== "uvl") return;
      if (!Number.isFinite(ld.start) || !Number.isFinite(ld.end) || ld.end <= ld.start) return;
      const x1 = mapX(ld.start), x2 = mapX(ld.end);
      const w1 = Number(ld.mag) || 0;
      const w2 = ld.type === "uvl" ? (Number(ld.end_mag) || 0) : w1;
      const maxH = 54;
      const h1 = (w1 / maxW) * maxH;
      const h2 = (w2 / maxW) * maxH;
      const topY1 = beamY - 4 - h1;
      const topY2 = beamY - 4 - h2;

      svg += `<polygon points="${x1},${beamY - 4} ${x1},${topY1} ${x2},${topY2} ${x2},${beamY - 4}" fill="var(--blue-soft)" opacity="0.72" stroke="var(--text)" stroke-width="1.2"/>`;
      const nArrows = Math.max(4, Math.min(18, Math.round((x2 - x1) / 34)));
      for (let i = 0; i <= nArrows; i++) {
        const t = i / nArrows;
        const ax = x1 + t * (x2 - x1);
        const wHere = w1 + t * (w2 - w1);
        const topY = topY1 + t * (topY2 - topY1);
        if (Math.abs(beamY - 4 - topY) > 7) {
          const endY = wHere >= 0 ? beamY - 7 : beamY + 7;
          const startY = wHere >= 0 ? topY : beamY + 4 - (wHere / maxW) * maxH;
          svg += `<line x1="${ax}" y1="${startY}" x2="${ax}" y2="${endY}" stroke="var(--text)" stroke-width="1.2" marker-end="url(#arrow-slate-${targetContainerId})"/>`;
        }
      }
      const labelTxt = ld.type === "udl" ? `${fmt(w1)} ${u.distributed}` : `${fmt(w1)} → ${fmt(w2)} ${u.distributed}`;
      const labelY = Math.min(topY1, topY2, beamY - 12) - 8;
      svg += `<text x="${(x1 + x2) / 2}" y="${Math.max(16, labelY)}" text-anchor="middle" font-size="12" font-weight="600" fill="var(--text)">${labelTxt}</text>`;
    });

    // Draw Point Loads & Moments
    state.loads.forEach((ld) => {
      if (!Number.isFinite(ld.start) || ld.start < 0 || ld.start > L) return;
      const px = mapX(ld.start);
      if (ld.type === "point" && Number.isFinite(ld.mag) && ld.mag !== 0) {
        const down = ld.mag > 0;
        const y1 = down ? beamY - 68 : beamY + 68;
        const y2 = down ? beamY - 8 : beamY + 8;
        svg += `<line x1="${px}" y1="${y1}" x2="${px}" y2="${y2}" stroke="var(--amber)" stroke-width="2.4" marker-end="url(#arrow-orange-${targetContainerId})"/>`;
        svg += `<text x="${px}" y="${down ? y1 - 7 : y1 + 14}" text-anchor="middle" font-size="12" font-weight="700" fill="var(--amber)">${fmt(Math.abs(ld.mag))} ${u.force}</text>`;
      } else if (ld.type === "moment" && Number.isFinite(ld.mag) && ld.mag !== 0) {
        const cw = ld.mag > 0;
        const dPath = cw
          ? `M ${px - 16} ${beamY - 18} A 22 22 0 1 1 ${px + 16} ${beamY - 18}`
          : `M ${px + 16} ${beamY - 18} A 22 22 0 1 0 ${px - 16} ${beamY - 18}`;
        svg += `<path d="${dPath}" fill="none" stroke="var(--purple)" stroke-width="2.2" marker-end="url(#arrow-purple-${targetContainerId})"/>`;
        svg += `<text x="${px}" y="${beamY - 46}" text-anchor="middle" font-size="12" font-weight="700" fill="var(--purple)">${fmt(Math.abs(ld.mag))} ${u.moment} (${cw ? "CW" : "CCW"})</text>`;
      }
    });

    // Draw Supports & Labels
    const sortedSups = [...state.supports].filter((s) => Number.isFinite(s.x) && s.x >= 0 && s.x <= L).sort((a, b) => a.x - b.x);
    sortedSups.forEach((sup, idx) => {
      const sx = mapX(sup.x);
      const lbl = uiPrefs.fbdLabelMode === "letter" ? String.fromCharCode(65 + idx) : `${fmt(sup.x)}`;
      if (sup.type === "pin") {
        svg += `<polygon points="${sx},${beamY + 4} ${sx - 12},${beamY + 24} ${sx + 12},${beamY + 24}" fill="var(--surface)" stroke="var(--text)" stroke-width="2"/>`;
        svg += `<rect x="${sx - 17}" y="${beamY + 24}" width="34" height="7" fill="url(#hatch-${targetContainerId})"/>`;
        svg += `<line x1="${sx - 17}" y1="${beamY + 24}" x2="${sx + 17}" y2="${beamY + 24}" stroke="var(--text)" stroke-width="1.6"/>`;
      } else if (sup.type === "roller") {
        svg += `<polygon points="${sx},${beamY + 4} ${sx - 11},${beamY + 20} ${sx + 11},${beamY + 20}" fill="var(--surface)" stroke="var(--text)" stroke-width="2"/>`;
        [-7, 0, 7].forEach((dx) => {
          svg += `<circle cx="${sx + dx}" cy="${beamY + 24}" r="2.6" fill="var(--surface)" stroke="var(--text)" stroke-width="1.4"/>`;
        });
        svg += `<rect x="${sx - 17}" y="${beamY + 27}" width="34" height="7" fill="url(#hatch-${targetContainerId})"/>`;
        svg += `<line x1="${sx - 17}" y1="${beamY + 27}" x2="${sx + 17}" y2="${beamY + 27}" stroke="var(--text)" stroke-width="1.6"/>`;
      } else if (sup.type === "fixed") {
        const wallX = sup.x > L / 2 ? sx + 1 : sx - 11;
        svg += `<rect x="${wallX}" y="${beamY - 30}" width="10" height="60" fill="url(#hatch-${targetContainerId})" stroke="var(--text)" stroke-width="1.5"/>`;
      } else if (sup.type === "hinge") {
        svg += `<circle cx="${sx}" cy="${beamY}" r="6" fill="var(--surface)" stroke="var(--text)" stroke-width="2.2"/>`;
        svg += `<circle cx="${sx}" cy="${beamY}" r="2.2" fill="var(--text)"/>`;
      } else if (sup.type === "spring") {
        let p = `M ${sx} ${beamY + 4} L ${sx} ${beamY + 9} `;
        for (let c = 0; c < 4; c++) {
          const cy = beamY + 9 + c * 6;
          p += `L ${sx + (c % 2 === 0 ? 7 : -7)} ${cy + 3} `;
        }
        p += `L ${sx} ${beamY + 34}`;
        svg += `<path d="${p}" fill="none" stroke="var(--accent)" stroke-width="2"/>`;
        svg += `<line x1="${sx - 14}" y1="${beamY + 34}" x2="${sx + 14}" y2="${beamY + 34}" stroke="var(--text)" stroke-width="1.6"/>`;
        svg += `<text x="${sx + 14}" y="${beamY + 26}" font-size="11" font-weight="600" fill="var(--accent)">k=${fmt(sup.k, 1)}</text>`;
      }

      // Solved reaction arrows & values if passed
      if (solvedReactions) {
        const sr = solvedReactions.find((r) => Math.abs(r.x - sup.x) < 1e-6);
        if (sr && sr.type !== "hinge") {
          const up = sr.R_y >= 0;
          const ryLabel = uiPrefs.fbdLabelMode === "letter" ? `R_${sr.label}` : `R_${fmt(sr.x)}`;
          svg += `<text x="${sx}" y="${beamY + 52}" text-anchor="middle" font-size="11.5" font-weight="700" fill="var(--accent)">${ryLabel}=${fmt(sr.R_y)} ${u.force}${up ? " ↑" : " ↓"}</text>`;
          if (sr.type === "fixed" && Math.abs(sr.M_r) > 1e-8) {
            svg += `<text x="${sx}" y="${beamY + 66}" text-anchor="middle" font-size="11" font-weight="600" fill="var(--purple)">M=${fmt(sr.M_r)} ${u.moment}</text>`;
          }
        }
      } else {
        svg += `<text x="${sx}" y="${beamY + 46}" text-anchor="middle" font-size="11.5" font-weight="700" fill="var(--text-muted)">${lbl}</text>`;
      }
    });

    // Bottom Dimension Ticks
    const keySet = new Set([0, L]);
    sortedSups.forEach((s) => keySet.add(s.x));
    state.loads.forEach((ld) => {
      if (Number.isFinite(ld.start) && ld.start >= 0 && ld.start <= L) keySet.add(ld.start);
      if (Number.isFinite(ld.end) && ld.end >= 0 && ld.end <= L) keySet.add(ld.end);
    });
    const keys = [...keySet].sort((a, b) => a - b);
    const dimY = H - 20;
    for (let i = 0; i < keys.length - 1; i++) {
      const d = keys[i + 1] - keys[i];
      if (d < 1e-6) continue;
      const x1 = mapX(keys[i]), x2 = mapX(keys[i + 1]);
      svg += `<line x1="${x1}" y1="${dimY - 6}" x2="${x1}" y2="${dimY + 6}" stroke="var(--text-soft)" stroke-width="1"/>`;
      svg += `<line x1="${x2}" y1="${dimY - 6}" x2="${x2}" y2="${dimY + 6}" stroke="var(--text-soft)" stroke-width="1"/>`;
      svg += `<line x1="${x1}" y1="${dimY}" x2="${x2}" y2="${dimY}" stroke="var(--text-soft)" stroke-width="1"/>`;
      svg += `<text x="${(x1 + x2) / 2}" y="${dimY - 4}" text-anchor="middle" font-size="11" fill="var(--text-muted)">${fmt(d)} ${u.length}</text>`;
    }

    svg += `</svg>`;
    container.innerHTML = svg;
  }

  // Live Stability & Validation Polling
  function scheduleValidate() {
    clearTimeout(validateTimer);
    validateTimer = setTimeout(runValidate, 130);
  }

  async function runValidate() {
    try {
      const res = await fetch("/api/validate", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(buildPayload()),
      });
      if (!res.ok) return;
      const data = await res.json();
      const dsiEl = $("kpi-dsi");
      const badge = $("live-validation-badge");
      const alertBox = $("stability-alert");

      if (!data.is_valid) {
        dsiEl.textContent = "Invalid Inputs";
        dsiEl.classList.add("unstable");
        badge.textContent = data.errors[0] || "Check inputs";
        badge.classList.remove("hidden");
        alertBox.classList.add("hidden");
      } else if (!data.is_stable) {
        dsiEl.textContent = "Unstable Mechanism";
        dsiEl.classList.add("unstable");
        badge.textContent = "Unstable";
        badge.classList.remove("hidden");
        alertBox.innerHTML = `
          <strong>⚠ ${data.title}</strong>
          <div>${data.detail}</div>
          <div class="alert-fix"><strong>Actionable Fix:</strong> ${data.actionable_fix}</div>
        `;
        alertBox.classList.remove("hidden");
      } else {
        dsiEl.classList.remove("unstable");
        dsiEl.textContent = `DSI = ${data.dsi} · ${data.dsi === 0 ? "Determinate" : "Indeterminate"}`;
        badge.classList.add("hidden");
        alertBox.classList.add("hidden");
        if (uiPrefs.autoSolve) {
          clearTimeout(autoSolveTimer);
          autoSolveTimer = setTimeout(() => solveBeamNow({ silent: true, scroll: false }), 220);
        }
      }
    } catch (_) {}
  }

  function buildPayload() {
    return {
      unit_system: state.unit_system,
      length: Number(state.length),
      rigidity: state.rigidity,
      supports: state.supports.map((s) => ({
        type: s.type,
        x: Number(s.x),
        k: s.type === "spring" ? Number(s.k) : null,
        settlement: state.enable_settlement ? Number(s.settlement || 0) : 0,
      })),
      enable_settlement: state.enable_settlement,
      loads: state.loads.map((l) => ({
        type: l.type,
        mag: Number(l.mag),
        end_mag: l.type === "uvl" ? Number(l.end_mag) : null,
        start: Number(l.start),
        end: l.type === "udl" || l.type === "uvl" ? Number(l.end) : null,
        apply_to: l.apply_to || "auto",
      })),
      inspect_x: uiPrefs.defTargetX,
      virtual_work_x: uiPrefs.defTargetX,
      virtual_work_qty: uiPrefs.vwQty,
      conjugate_x: uiPrefs.defTargetX,
      amm_x: uiPrefs.defTargetX,
    };
  }

  // -------------------------------------------------------------------------
  // Solve Beam & Render 8 Result Tabs
  // -------------------------------------------------------------------------
  async function solveBeamNow(opts = {}) {
    const { silent = false, scroll = true } = opts;
    const btn = $("btn-solve");
    if (!silent) {
      btn.disabled = true;
      btn.textContent = "⏳ Solving...";
    }
    try {
      const res = await fetch("/api/solve", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(buildPayload()),
      });
      const data = await res.json();
      if (!res.ok) {
        const d = data.detail || {};
        if (!silent) showToast(d.title || "Solver error — check inputs");
        $("stability-alert").innerHTML = `<strong>⚠ ${d.title || "Solver Error"}</strong><div>${d.detail || ""}</div>` +
          (d.actionable_fix ? `<div class="alert-fix"><strong>Actionable Fix:</strong> ${d.actionable_fix}</div>` : "");
        $("stability-alert").classList.remove("hidden");
        $("stale-indicator").classList.add("hidden");
        return;
      }
      lastSolved = data;
      uiPrefs.defTargetX = data.inspection.x;
      $("stale-indicator").classList.add("hidden");
      $("results-section").classList.remove("hidden");
      renderAllResultTabs();
      if (scroll) {
        $("results-section").scrollIntoView({ behavior: "smooth", block: "start" });
      }
      if (!silent) showToast("Beam solved cleanly!");
    } catch (err) {
      if (!silent) showToast("Failed to reach solver API.");
    } finally {
      btn.disabled = false;
      btn.textContent = "▶ Solve Beam";
    }
  }

  function renderMath(el) {
    if (window.renderMathInElement && el) {
      window.renderMathInElement(el, {
        delimiters: [
          { left: "$$", right: "$$", display: true },
          { left: "\\[", right: "\\]", display: true },
          { left: "$", right: "$", display: false },
          { left: "\\(", right: "\\)", display: false },
        ],
        throwOnError: false,
      });
    }
  }

  function renderAllResultTabs() {
    if (!lastSolved) return;
    renderDiagramsTab();
    renderExactResultsTab();
    renderInspectionTab();
    renderDeflectionTab();
    renderEquationsTab();
    renderEquilibriumTab();
    renderStressTab();
    renderExportTab();
  }

  // Tab 1: Diagrams (Static Interactive SVG + Optional Plotly)
  function renderDiagramsTab() {
    const out = $("diagrams-output");
    const cd = lastSolved.chart_data;
    const u = lastSolved.units;

    out.innerHTML = `
      <div class="diagram-card">
        <div class="diagram-card-head"><h3>Solved Free-Body Diagram (Reactions)</h3></div>
        <div id="solved-fbd-slot" class="fbd-wrap"></div>
      </div>
    `;
    renderLiveFBD(lastSolved.support_results, "solved-fbd-slot");

    const specs = [
      { key: "V", title: `Shear Force Diagram — V(x) (${u.force})`, color: "#0f766e", fill: "rgba(15,118,110,0.14)", flip: uiPrefs.flipSfd, unit: u.force, mult: 1, zc: cd.v_zero_crossings },
      { key: "M", title: `Bending Moment Diagram — M(x) (${u.moment})`, color: "#1d4ed8", fill: "rgba(29,78,216,0.14)", flip: uiPrefs.flipBmd, unit: u.moment, mult: 1, zc: cd.m_zero_crossings },
      { key: "theta", title: `Slope Diagram — θ(x) (mrad)`, color: "#6d28d9", fill: "rgba(109,40,217,0.13)", flip: false, unit: "mrad", mult: 1000, zc: [] },
      { key: "delta", title: `Deflection Curve — δ(x) (${u.small_length})`, color: "#c2410c", fill: "rgba(194,65,12,0.14)", flip: false, unit: u.small_length, mult: u.small_per_length, zc: [] },
    ];

    if (uiPrefs.interactiveCharts && window.Plotly) {
      const isDark = document.documentElement.getAttribute("data-theme") === "dark";
      specs.forEach((sp) => {
        const card = document.createElement("div");
        card.className = "diagram-card";
        card.innerHTML = `<div class="diagram-card-head"><h3>${sp.title}</h3></div><div id="plotly-${sp.key}" style="height:240px;"></div>`;
        out.appendChild(card);

        const sign = sp.flip ? -1 : 1;
        const ys = cd[sp.key].map((v) => v * sp.mult * sign);
        const traces = [{
          x: cd.x, y: ys, type: "scatter", mode: "lines", fill: "tozeroy",
          fillcolor: sp.fill, line: { color: sp.color, width: 2.3 }, name: sp.key,
          hovertemplate: `x = %{x:.3f} ${u.length}<br>val = %{y:.${uiPrefs.decimals}f} ${sp.unit}<extra></extra>`,
        }];
        if (sp.zc && sp.zc.length && sp.key === "V") {
          traces.push({
            x: sp.zc, y: sp.zc.map(() => 0), type: "scatter", mode: "markers",
            marker: { size: 8, color: "#f59e0b", line: { color: "#111", width: 1 } },
            name: "V = 0", hovertemplate: "V = 0 at x = %{x:.3f}<extra></extra>",
          });
        }
        window.Plotly.newPlot(`plotly-${sp.key}`, traces, {
          margin: { t: 10, r: 20, b: 36, l: 58 },
          paper_bgcolor: "transparent", plot_bgcolor: "transparent",
          font: { color: isDark ? "#cbd5e1" : "#334155", family: "Inter, sans-serif", size: 11 },
          xaxis: { title: `x (${u.length})`, gridcolor: isDark ? "#1e293b" : "#e2e8f0" },
          yaxis: { title: sp.unit, zerolinecolor: isDark ? "#64748b" : "#94a3b8", gridcolor: isDark ? "#1e293b" : "#e2e8f0" },
          showlegend: false,
        }, { responsive: true });
      });
      return;
    }

    // Crisp Built-In Interactive SVG Charts
    specs.forEach((sp) => {
      const card = document.createElement("div");
      card.className = "diagram-card";
      const readoutId = `readout-${sp.key}`;
      card.innerHTML = `
        <div class="diagram-card-head">
          <h3>${sp.title}</h3>
          <span id="${readoutId}" class="hover-readout mono">Hover diagram to inspect</span>
        </div>
        <div class="svg-chart-wrap" id="svgwrap-${sp.key}"></div>
      `;
      out.appendChild(card);

      const sign = sp.flip ? -1 : 1;
      const ys = cd[sp.key].map((v) => v * sp.mult * sign);
      drawSVGDiagram(`svgwrap-${sp.key}`, readoutId, cd.x, ys, sp.color, sp.fill, sp.unit, u.length, sp.zc);
    });
  }

  function drawSVGDiagram(containerId, readoutId, xs, ys, color, fill, yUnit, xUnit, zeroCrossings) {
    const W = 820, H = 200, padL = 62, padR = 26, padT = 22, padB = 28;
    const plotW = W - padL - padR;
    const plotH = H - padT - padB;
    const xMax = xs[xs.length - 1] || 1;
    let yMin = Math.min(0, ...ys), yMax = Math.max(0, ...ys);
    if (Math.abs(yMax - yMin) < 1e-12) { yMax = 1; yMin = -1; }
    const yPad = (yMax - yMin) * 0.14;
    yMin -= yPad; yMax += yPad;

    const sx = (x) => padL + (x / xMax) * plotW;
    const sy = (y) => padT + ((yMax - y) / (yMax - yMin)) * plotH;
    const y0 = sy(0);

    let polyPts = `${sx(xs[0]).toFixed(1)},${y0.toFixed(1)} `;
    let linePts = "";
    for (let i = 0; i < xs.length; i++) {
      const px = sx(xs[i]).toFixed(1), py = sy(ys[i]).toFixed(1);
      polyPts += `${px},${py} `;
      linePts += `${px},${py} `;
    }
    polyPts += `${sx(xs[xs.length - 1]).toFixed(1)},${y0.toFixed(1)}`;

    // Peak annotations
    let maxIdx = 0, minIdx = 0;
    for (let i = 1; i < ys.length; i++) {
      if (ys[i] > ys[maxIdx]) maxIdx = i;
      if (ys[i] < ys[minIdx]) minIdx = i;
    }

    let labelsSvg = "";
    if (uiPrefs.peakLabels) {
      if (Math.abs(ys[maxIdx]) > 1e-9) {
        const px = sx(xs[maxIdx]), py = sy(ys[maxIdx]);
        labelsSvg += `<circle cx="${px}" cy="${py}" r="3.5" fill="${color}"/>`;
        labelsSvg += `<text x="${Math.min(W - 45, Math.max(padL + 20, px))}" y="${Math.max(14, py - 7)}" text-anchor="middle" font-size="11" font-weight="700" fill="${color}">${fmt(ys[maxIdx])}</text>`;
      }
      if (Math.abs(ys[minIdx]) > 1e-9 && minIdx !== maxIdx) {
        const px = sx(xs[minIdx]), py = sy(ys[minIdx]);
        labelsSvg += `<circle cx="${px}" cy="${py}" r="3.5" fill="${color}"/>`;
        labelsSvg += `<text x="${Math.min(W - 45, Math.max(padL + 20, px))}" y="${Math.min(H - 6, py + 14)}" text-anchor="middle" font-size="11" font-weight="700" fill="${color}">${fmt(ys[minIdx])}</text>`;
      }
      (zeroCrossings || []).forEach((zx) => {
        const px = sx(zx);
        labelsSvg += `<circle cx="${px}" cy="${y0}" r="4" fill="#f59e0b" stroke="#111" stroke-width="1"/>`;
        labelsSvg += `<text x="${px}" y="${y0 - 8}" text-anchor="middle" font-size="10" fill="var(--text-muted)">x=${fmt(zx)}</text>`;
      });
    }

    const wrap = $(containerId);
    wrap.innerHTML = `
      <svg class="svg-chart" viewBox="0 0 ${W} ${H}">
        <line x1="${padL}" y1="${padT}" x2="${padL}" y2="${H - padB}" stroke="var(--border-strong)" stroke-width="1"/>
        <line x1="${padL}" y1="${y0}" x2="${W - padR}" y2="${y0}" stroke="var(--text-soft)" stroke-width="1.2" stroke-dasharray="4 3"/>
        <polygon points="${polyPts}" fill="${fill}" />
        <polyline points="${linePts}" fill="none" stroke="${color}" stroke-width="2.2" />
        ${labelsSvg}
        <line class="hover-line hidden" x1="0" y1="${padT}" x2="0" y2="${H - padB}" stroke="var(--text-muted)" stroke-width="1" stroke-dasharray="3 3"/>
        <circle class="hover-dot hidden" cx="0" cy="0" r="4" fill="${color}" stroke="#fff" stroke-width="1.5"/>
        <text x="${padL - 6}" y="${y0 + 4}" text-anchor="end" font-size="10" fill="var(--text-muted)">0</text>
        <text x="${padL}" y="${H - 8}" text-anchor="middle" font-size="10" fill="var(--text-muted)">0</text>
        <text x="${W - padR}" y="${H - 8}" text-anchor="middle" font-size="10" fill="var(--text-muted)">${fmt(xMax)} ${xUnit}</text>
      </svg>
    `;

    const svgEl = wrap.querySelector("svg");
    const hLine = wrap.querySelector(".hover-line");
    const hDot = wrap.querySelector(".hover-dot");
    const readout = $(readoutId);

    svgEl.addEventListener("mousemove", (e) => {
      const rect = svgEl.getBoundingClientRect();
      const svgX = ((e.clientX - rect.left) / rect.width) * W;
      const frac = Math.max(0, Math.min(1, (svgX - padL) / plotW));
      const xTarget = frac * xMax;
      let best = 0;
      for (let i = 1; i < xs.length; i++) {
        if (Math.abs(xs[i] - xTarget) < Math.abs(xs[best] - xTarget)) best = i;
      }
      const px = sx(xs[best]), py = sy(ys[best]);
      hLine.setAttribute("x1", px); hLine.setAttribute("x2", px); hLine.classList.remove("hidden");
      hDot.setAttribute("cx", px); hDot.setAttribute("cy", py); hDot.classList.remove("hidden");
      readout.textContent = `x = ${fmt(xs[best])} ${xUnit} · value = ${fmt(ys[best])} ${yUnit}`;
    });
    svgEl.addEventListener("mouseleave", () => {
      hLine.classList.add("hidden");
      hDot.classList.add("hidden");
    });
  }

  // Tab 2: Exact Results
  function renderExactResultsTab() {
    const u = lastSolved.units;
    const ex = lastSolved.extremes;
    const el = $("panel-exact");
    const cards = [
      { title: `Shear (V, ${u.force})`, d: ex.shear, mult: 1 },
      { title: `Moment (M, ${u.moment})`, d: ex.moment, mult: 1 },
      { title: `Slope (θ, rad)`, d: ex.slope, mult: 1 },
      { title: `Deflection (δ, ${u.small_length})`, d: ex.deflection, mult: u.small_per_length },
    ];

    let html = `<div class="card-header"><h3>Maximum Values Summary</h3><span class="badge-ok">Residual: |∑Fy|=${lastSolved.equilibrium_residual.sum_fy.toExponential(1)}, |∑M₀|=${lastSolved.equilibrium_residual.sum_m0.toExponential(1)}</span></div>`;
    html += `<div class="stats-grid">`;
    cards.forEach((c) => {
      html += `<div class="stat-box"><h4>${c.title}</h4>
        <div class="stat-row"><span>Max Positive</span><strong class="mono">${fmt(c.d.max_pos * c.mult)} @ ${fmt(c.d.max_pos_x)} ${u.length}</strong></div>
        <div class="stat-row"><span>Max Negative</span><strong class="mono">${fmt(c.d.max_neg * c.mult)} @ ${fmt(c.d.max_neg_x)} ${u.length}</strong></div>
        <div class="stat-row"><span>Absolute Max</span><strong class="mono">${fmt(c.d.abs_max * c.mult)} @ ${fmt(c.d.abs_max_x)} ${u.length}</strong></div>
      </div>`;
    });
    html += `</div>`;

    html += `<h3>Support &amp; Node Analysis</h3><div class="table-scroll"><table class="data-table"><thead><tr>
      <th>Node</th><th>Type</th><th>Location (${u.length})</th><th>R_y (${u.force})</th><th>M_r (${u.moment})</th><th>V_int (${u.force})</th><th>M_int (${u.moment})</th><th>Slope θ (rad)</th>
    </tr></thead><tbody>`;
    lastSolved.support_results.forEach((sr) => {
      const slopeCell = sr.type === "hinge"
        ? `L: ${fmt(sr.theta_left, 5)}<br>R: ${fmt(sr.theta_right, 5)}`
        : `${fmt(sr.theta_right, 5)} (${fmt(sr.theta_right * 180 / Math.PI, 3)}°)`;
      html += `<tr>
        <td><strong>${sr.label}</strong></td>
        <td>${sr.type.toUpperCase()}</td>
        <td class="mono">${fmt(sr.x)}</td>
        <td class="mono">${sr.type === "hinge" ? "—" : `${fmt(sr.R_y)} (${sr.R_y_rat})`}</td>
        <td class="mono">${sr.type === "fixed" ? `${fmt(sr.M_r)} (${sr.M_r_rat})` : "0"}</td>
        <td class="mono">${fmt(sr.V_int)}</td>
        <td class="mono">${fmt(sr.M_int)}</td>
        <td class="mono">${slopeCell}</td>
      </tr>`;
    });
    html += `</tbody></table></div>`;
    el.innerHTML = html;
  }

  // Tab 3: Inspection at x
  function renderInspectionTab() {
    const u = lastSolved.units;
    const ins = lastSolved.inspection;
    const el = $("panel-inspection");
    el.innerHTML = `
      <div class="inspector-bar">
        <label class="field-label" style="margin:0;">Find Value at x (${u.length}):</label>
        <input id="inspect-slider" type="range" min="0" max="${state.length}" step="0.01" value="${ins.x}" />
        <input id="inspect-input" class="input-control mono" style="width:110px;" type="number" step="any" min="0" max="${state.length}" value="${ins.x}" />
      </div>
      <div id="inspect-readout" class="stats-grid"></div>
    `;
    const updateCard = (d) => {
      $("inspect-readout").innerHTML = `
        <div class="stat-box"><h4>Shear Force V</h4><strong class="mono">${fmt(d.V)} ${u.force}</strong>${d.has_jump ? `<div class="helper-note">L: ${fmt(d.V_left)} | R: ${fmt(d.V_right)}</div>` : ""}</div>
        <div class="stat-box"><h4>Bending Moment M</h4><strong class="mono">${fmt(d.M)} ${u.moment}</strong>${d.has_jump ? `<div class="helper-note">L: ${fmt(d.M_left)} | R: ${fmt(d.M_right)}</div>` : ""}</div>
        <div class="stat-box"><h4>Slope θ</h4><strong class="mono">${fmt(d.theta_rad, 6)} rad</strong><div class="helper-note">${fmt(d.theta_deg, 4)}°</div></div>
        <div class="stat-box"><h4>Deflection δ</h4><strong class="mono">${fmt(d.delta_small, 4)} ${u.small_length}</strong><div class="helper-note">${fmt(d.delta, 6)} ${u.length}</div></div>
      `;
    };
    updateCard(ins);

    let tid = null;
    const triggerInspect = (xv) => {
      const clamped = Math.max(0, Math.min(state.length, xv));
      uiPrefs.defTargetX = clamped;
      clearTimeout(tid);
      tid = setTimeout(async () => {
        const res = await fetch("/api/inspect", {
          method: "POST", headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ beam: buildPayload(), x: clamped }),
        });
        if (res.ok) {
          const data = await res.json();
          lastSolved.inspection = data.inspection;
          lastSolved.deflection_methods.macaulay = data.macaulay;
          updateCard(data.inspection);
        }
      }, 90);
    };

    $("inspect-slider").addEventListener("input", (e) => {
      $("inspect-input").value = e.target.value;
      triggerInspect(parseFloat(e.target.value));
    });
    $("inspect-input").addEventListener("input", (e) => {
      const v = parseFloat(e.target.value);
      if (Number.isFinite(v)) {
        $("inspect-slider").value = v;
        triggerInspect(v);
      }
    });
  }

  // Tab 4: Deflection (4 Analytical Methods)
  function renderDeflectionTab() {
    const el = $("panel-deflection");
    const u = lastSolved.units;
    el.innerHTML = `
      <div class="diagram-controls">
        <label class="field-label" style="margin:0;">Method:</label>
        <select id="select-def-method" class="input-control" style="width:auto;">
          <option value="macaulay" ${uiPrefs.defMethod === "macaulay" ? "selected" : ""}>Macaulay (Double Integration)</option>
          <option value="virtual_work" ${uiPrefs.defMethod === "virtual_work" ? "selected" : ""}>Virtual Work (Unit-Load Method)</option>
          <option value="conjugate_beam" ${uiPrefs.defMethod === "conjugate_beam" ? "selected" : ""}>Conjugate Beam (Moment by Parts)</option>
          <option value="area_moment" ${uiPrefs.defMethod === "area_moment" ? "selected" : ""}>Area-Moment Method (AMM)</option>
        </select>
        <label class="field-label" style="margin:0;">Target x (${u.length}):</label>
        <input id="def-target-x" class="input-control mono" style="width:96px;" type="number" step="any" min="0" max="${state.length}" value="${uiPrefs.defTargetX}" />
        <label class="switch-label"><input id="chk-terms-ei" type="checkbox" ${uiPrefs.inTermsOfEI ? "checked" : ""}/> In terms of EI</label>
        <button id="btn-recompute-def" class="btn btn-soft btn-sm" type="button">Evaluate</button>
      </div>
      <div id="def-method-body"></div>
    `;

    $("select-def-method").addEventListener("change", (e) => {
      uiPrefs.defMethod = e.target.value;
      recomputeDeflectionMethod();
    });
    $("btn-recompute-def").addEventListener("click", () => {
      uiPrefs.defTargetX = parseFloat($("def-target-x").value) || 0;
      uiPrefs.inTermsOfEI = $("chk-terms-ei").checked;
      recomputeDeflectionMethod();
    });
    renderDeflectionBody(lastSolved.deflection_methods[uiPrefs.defMethod]);
  }

  async function recomputeDeflectionMethod() {
    const res = await fetch("/api/deflection-method", {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        beam: buildPayload(),
        method: uiPrefs.defMethod,
        target_x: uiPrefs.defTargetX,
        qty: uiPrefs.vwQty,
        in_terms_of_ei: uiPrefs.inTermsOfEI,
      }),
    });
    if (res.ok) {
      const data = await res.json();
      lastSolved.deflection_methods[uiPrefs.defMethod] = data;
      renderDeflectionBody(data);
    }
  }

  function renderDeflectionBody(d) {
    const body = $("def-method-body");
    const u = lastSolved.units;
    if (!d) return;

    if (!d.supported) {
      body.innerHTML = `<div class="deriv-box">
        <h4>Method Scope Notice</h4>
        <p>${d.reason}</p>
        <button id="btn-switch-mac" class="btn btn-soft btn-sm" type="button">Switch to Macaulay</button>
      </div>`;
      $("btn-switch-mac").addEventListener("click", () => {
        uiPrefs.defMethod = "macaulay";
        $("select-def-method").value = "macaulay";
        renderDeflectionBody(lastSolved.deflection_methods.macaulay);
      });
      return;
    }

    if (uiPrefs.defMethod === "macaulay") {
      let html = "";
      if (d.load_extensions && d.load_extensions.length) {
        html += `<div class="deriv-box"><h4>Load Extension Breakdown (Macaulay Continuity)</h4>`;
        d.load_extensions.forEach((le) => { html += `<p class="helper-note"><strong>${le.load}:</strong> ${le.action}</p>`; });
        html += `</div>`;
      }
      html += `<div class="deriv-box"><h4>Governing Singularity Equations</h4>
        <div class="math-line">$$${d.m_equation_latex}$$</div>
        <div class="math-line">$$${d.theta_equation_latex}$$</div>
        <div class="math-line">$$${d.delta_equation_latex}$$</div>
      </div>`;
      html += `<div class="deriv-box"><h4>Boundary Conditions &amp; Integration Constants</h4>`;
      d.bc_lines.forEach((l) => { html += `<div class="math-line">$$${l}$$</div>`; });
      html += `<div class="math-line">$$${d.constants.C1_latex}, \\qquad ${d.constants.C2_latex}$$</div></div>`;

      html += `<div class="deriv-box"><h4>Bracket Check at x = ${fmt(d.target_x)} ${u.length} → δ = ${fmt(d.eval.delta_small, 4)} ${u.small_length}</h4>
        <div class="table-scroll"><table class="data-table"><thead><tr><th>Bracket</th><th>Source</th><th>Check (x − a)</th><th>Status</th></tr></thead><tbody>`;
      d.brackets.forEach((b) => {
        html += `<tr><td class="mono">$${b.bracket}$</td><td>${b.source}</td><td class="mono">${b.check_val}</td><td><span class="${b.active ? "badge-ok" : "badge-drop"}">${b.status}</span></td></tr>`;
      });
      html += `</tbody></table></div></div>`;
      body.innerHTML = html;
      renderMath(body);
      return;
    }

    if (uiPrefs.defMethod === "virtual_work") {
      let html = `<div class="deriv-box"><h4>Virtual Work (Unit-Load Method) at x = ${fmt(d.target_x)} ${u.length}</h4>`;
      html += `<p class="helper-note">Virtual reactions for unit load at x = ${fmt(d.target_x)} ${u.length}: ` +
        d.virtual_reactions.map((r) => `${r.label}: $${r.R_y_latex}$`).join(", ") + `</p>`;
      d.intervals.forEach((iv) => {
        html += `<div class="math-line">$$\\int_{${iv.interval_latex}} \\frac{(${iv.M_latex})(${iv.m_latex})}{EI}\\,dx = ${iv.val_latex}$$</div>`;
      });
      html += `<div class="math-line">$$\\delta(${fmt(d.target_x)}) = ${d.final_symbolic_latex} \\approx ${fmt(d.exact_display, 5)}\\,\\text{${d.unit_display}}$$</div></div>`;
      body.innerHTML = html;
      renderMath(body);
      return;
    }

    if (uiPrefs.defMethod === "conjugate_beam") {
      let html = `<div class="deriv-box"><h4>Conjugate Beam Mapping</h4><table class="data-table"><thead><tr><th>Real Support</th><th>Conjugate Support</th></tr></thead><tbody>`;
      d.conjugate_supports.forEach((c) => { html += `<tr><td>${c.real}</td><td>${c.conjugate}</td></tr>`; });
      html += `</tbody></table></div>`;
      html += `<div class="deriv-box"><h4>M/EI Moment-by-Parts &amp; Result at x = ${fmt(d.target_x)} ${u.length}</h4>`;
      d.parts.forEach((p) => {
        html += `<div class="math-line">$$\\text{On } ${p.interval_latex}: \\quad \\frac{M}{EI} = ${p.M_over_EI_latex}, \\quad \\text{Area} = ${p.area_latex}$$</div>`;
      });
      html += `<p class="mono"><strong>θ(${fmt(d.target_x)}) = ${fmt(d.theta_rad, 6)} rad · δ(${fmt(d.target_x)}) = ${fmt(d.delta_small, 4)} ${d.small_unit}</strong></p></div>`;
      body.innerHTML = html;
      renderMath(body);
      return;
    }

    // Area-Moment Method
    let html = `<div class="deriv-box"><h4>Area-Moment Method (AMM) at x = ${fmt(d.target_x)} ${u.length}</h4>`;
    html += `<div class="math-line">$$${d.reference_latex}$$</div>`;
    d.geometric_lines.forEach((l) => { html += `<div class="math-line">$$${l}$$</div>`; });
    html += `</div>`;
    body.innerHTML = html;
    renderMath(body);
  }

  // Tab 5: Equation Method
  function renderEquationsTab() {
    const el = $("panel-equations");
    const eq = lastSolved.equations;
    let html = `
      <div class="diagram-controls">
        <h3 style="margin:0;">Piecewise Beam Integration</h3>
        <label class="switch-label" style="margin-left:auto;"><input id="chk-eq-frac" type="checkbox" ${uiPrefs.eqUseFractions ? "checked" : ""}/> Show Exact Fractions</label>
      </div>
    `;
    const f = uiPrefs.eqUseFractions;
    eq.sections.forEach((sec) => {
      html += `<div class="deriv-box">
        <div class="card-header" style="margin-bottom:6px;">
          <h4>Section ${sec.index}: $${sec.interval_latex}$</h4>
          ${sec.ratio_note ? `<span class="badge-info">${sec.ratio_note}</span>` : ""}
        </div>
        <div class="math-line">$$w(x) = ${f ? sec.w_frac : sec.w_dec}$$</div>
        <div class="math-line">$$V(x) = ${f ? sec.V_frac : sec.V_dec}$$</div>
        <div class="math-line">$$M(x) = ${f ? sec.M_frac : sec.M_dec}$$</div>
        <div class="math-line">$$${eq.ei_label}\\,\\theta(x) = ${f ? sec.EI_theta_frac : sec.EI_theta_dec}$$</div>
        <div class="math-line">$$${eq.ei_label}\\,\\delta(x) = ${f ? sec.EI_delta_frac : sec.EI_delta_dec}$$</div>
        <div class="helper-note">Active sources: ${sec.sources.join(" · ") || "None"}</div>
      </div>`;
    });
    el.innerHTML = html;
    $("chk-eq-frac").addEventListener("change", (e) => {
      uiPrefs.eqUseFractions = e.target.checked;
      renderEquationsTab();
    });
    renderMath(el);
  }

  // Tab 6: Equilibrium
  function renderEquilibriumTab() {
    const el = $("panel-equilibrium");
    const eqm = lastSolved.equilibrium;
    let html = `
      <div class="deriv-box">
        <div class="card-header">
          <h4>Method: ${eqm.method}</h4>
          <span class="badge-info">${eqm.badge}</span>
        </div>
        <div class="math-line">$$${eqm.governing_latex}$$</div>
      </div>
    `;
    eqm.steps.forEach((st) => {
      html += `<div class="deriv-box"><h4>${st.title}</h4>`;
      st.lines_latex.forEach((l) => { html += `<div class="math-line">$$${l}$$</div>`; });
      html += `</div>`;
    });
    el.innerHTML = html;
    renderMath(el);
  }

  // Tab 7: Stress Analysis
  function renderStressTab() {
    const el = $("panel-stress");
    const st = lastSolved.stress;
    if (!st.available) {
      el.innerHTML = `<div class="deriv-box"><h4>Stress Analysis</h4><p>${st.reason}</p></div>`;
      return;
    }
    el.innerHTML = `
      <div class="deriv-box">
        <h4>Maximum Flexural &amp; Shear Stress — ${st.description}</h4>
        <div class="stats-grid" style="margin-top:10px;">
          <div class="stat-box">
            <h4>Max Bending Stress (σ = |M|c / I)</h4>
            <strong class="mono" style="font-size:1.25rem;color:var(--accent);">${st.sigma_max !== null ? `${fmt(st.sigma_max, 4)} ${st.stress_unit}` : "Set c > 0"}</strong>
            <div class="helper-note">|M|_max = ${fmt(st.max_abs_moment)} ${st.moment_unit}</div>
          </div>
          <div class="stat-box">
            <h4>Max Shear Stress (τ = |V|Q / Ib)</h4>
            <strong class="mono" style="font-size:1.25rem;color:var(--blue);">${st.tau_max !== null ? `${fmt(st.tau_max, 4)} ${st.stress_unit}` : "Set Q, b > 0"}</strong>
            <div class="helper-note">|V|_max = ${fmt(st.max_abs_shear)} ${st.force_unit}</div>
          </div>
          <div class="stat-box">
            <h4>Section Properties</h4>
            <div class="stat-row"><span>Inertia I</span><strong class="mono">${Number(st.I).toExponential(3)} ${st.inertia_unit}</strong></div>
            <div class="stat-row"><span>Extreme c</span><strong class="mono">${fmt(st.c)} ${st.small_unit}</strong></div>
            <div class="stat-row"><span>First Moment Q</span><strong class="mono">${Number(st.Q).toExponential(3)} ${st.first_moment_unit}</strong></div>
            <div class="stat-row"><span>NA Width b</span><strong class="mono">${fmt(st.b_na)} ${st.small_unit}</strong></div>
          </div>
        </div>
      </div>
    `;
  }

  // Tab 8: Export (.tex / PDF / Print)
  function renderExportTab() {
    const el = $("panel-export");
    const dsi = lastSolved.dsi || 0;
    el.innerHTML = `
      <div class="deriv-box">
        <h4>Export Reports &amp; LaTeX Source</h4>
        ${dsi === 0 && !lastSolved.has_spring ? `<label class="switch-label" style="margin-bottom:12px;"><input id="chk-exp-vw" type="checkbox" checked /> Include Virtual Work derivation (x = ${fmt(uiPrefs.defTargetX)})</label>` : ""}
        <div style="display:flex;flex-wrap:wrap;gap:10px;margin-top:8px;">
          <button id="btn-dl-tex-full" class="btn btn-primary" type="button">⬇ Complete Solution Manual (.tex)</button>
          <button id="btn-dl-tex-step" class="btn btn-soft" type="button">⬇ Step-by-Step Derivation (.tex)</button>
          <button id="btn-print-pdf" class="btn btn-outline" type="button">🖨 Print / Save as PDF</button>
        </div>
        <p class="helper-note" style="margin-top:10px;">Tip: "Print / Save as PDF" generates a clean, ad-free textbook report directly from your browser.</p>
      </div>
    `;
    const dlTex = async (mode) => {
      const incVw = $("chk-exp-vw") ? $("chk-exp-vw").checked : false;
      const res = await fetch("/api/export/tex", {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ beam: buildPayload(), mode, include_vw: incVw, target_x: uiPrefs.defTargetX }),
      });
      if (res.ok) {
        const blob = await res.blob();
        const url = URL.createObjectURL(blob);
        const a = document.createElement("a");
        a.href = url; a.download = `beam_solution_${mode}.tex`; a.click();
        URL.revokeObjectURL(url);
        showToast("LaTeX (.tex) downloaded!");
      }
    };
    $("btn-dl-tex-full").addEventListener("click", () => dlTex("complete"));
    $("btn-dl-tex-step").addEventListener("click", () => dlTex("step_by_step"));
    $("btn-print-pdf").addEventListener("click", () => window.print());
  }

  // Presets
  function applyPreset(name) {
    const u = activeUnits();
    const L = u.default_L || 10;
    state.length = L;
    state.enable_settlement = false;
    $("toggle-settlement").checked = false;
    state.rigidity.mode = "separate";

    if (name === "simply_supported") {
      state.supports = [{ type: "pin", x: 0, k: 5000, settlement: 0 }, { type: "roller", x: L, k: 5000, settlement: 0 }];
      state.loads = [{ type: "udl", mag: u.default_udl, start: 0, end: L, apply_to: "auto" }, { type: "point", mag: u.default_point_load, start: +(L * 0.3).toFixed(2), apply_to: "auto" }];
    } else if (name === "cantilever") {
      state.supports = [{ type: "fixed", x: 0, k: 5000, settlement: 0 }];
      state.loads = [{ type: "uvl", mag: 0, end_mag: u.default_udl * 0.6, start: 0, end: +(L * 0.6).toFixed(2), apply_to: "auto" }, { type: "point", mag: -u.default_point_load * 0.6, start: +(L * 0.8).toFixed(2), apply_to: "auto" }, { type: "moment", mag: u.default_point_load * 0.8, start: L, apply_to: "auto" }];
    } else if (name === "overhang") {
      state.supports = [{ type: "pin", x: +(L * 0.2).toFixed(2), k: 5000, settlement: 0 }, { type: "roller", x: +(L * 0.8).toFixed(2), k: 5000, settlement: 0 }];
      state.loads = [{ type: "udl", mag: u.default_udl * 0.5, start: 0, end: +(L * 0.2).toFixed(2), apply_to: "auto" }, { type: "udl", mag: u.default_udl * 0.4, start: +(L * 0.8).toFixed(2), end: L, apply_to: "auto" }];
    } else if (name === "hinge") {
      const hx = +(L * 0.4).toFixed(2);
      state.supports = [{ type: "fixed", x: 0, k: 5000, settlement: 0 }, { type: "hinge", x: hx, k: 5000, settlement: 0 }, { type: "roller", x: L, k: 5000, settlement: 0 }];
      state.loads = [{ type: "udl", mag: u.default_udl * 0.2, start: 0, end: L, apply_to: "auto" }, { type: "moment", mag: u.default_point_load, start: hx, apply_to: "right" }];
    } else if (name === "continuous") {
      state.supports = [{ type: "pin", x: 0, k: 5000, settlement: 0 }, { type: "roller", x: +(L * 0.5).toFixed(2), k: 5000, settlement: 0 }, { type: "roller", x: L, k: 5000, settlement: 0 }];
      state.loads = [{ type: "udl", mag: u.default_udl, start: 0, end: L, apply_to: "auto" }, { type: "point", mag: u.default_point_load, start: +(L * 0.3).toFixed(2), apply_to: "auto" }];
    } else if (name === "spring") {
      state.enable_settlement = true;
      $("toggle-settlement").checked = true;
      state.supports = [{ type: "pin", x: 0, k: 5000, settlement: 0 }, { type: "spring", x: +(L * 0.5).toFixed(2), k: 5000, settlement: 0.02 }, { type: "roller", x: L, k: 5000, settlement: 0 }];
      state.loads = [{ type: "udl", mag: u.default_udl * 0.2, start: 0, end: L, apply_to: "auto" }];
    }
    document.querySelectorAll("[data-preset]").forEach((c) => {
      c.classList.toggle("active", c.dataset.preset === name);
    });
    syncAllUI();
    markDirty();
    solveBeamNow({ silent: false, scroll: false });
  }

  function syncAllUI() {
    $("select-units").value = state.unit_system;
    $("input-length").value = state.length;
    $("toggle-settlement").checked = state.enable_settlement;
    updateUnitLabels();
    syncRigidityUI();
    renderSupportsTable();
    renderLoadsTable();
    updateSummaryKPIs();
    renderLiveFBD();
  }

  // Initialization & Event Wiring
  async function init() {
    try {
      const res = await fetch("/api/units");
      if (res.ok) unitsMap = await res.json();
    } catch (_) {}

    loadInitialState();
    const savedTheme = localStorage.getItem(THEME_KEY) || "light";
    applyTheme(savedTheme);
    const setDrawerOpen = (open) => {
      $("sidebar").classList.toggle("collapsed", !open);
      const isOverlay = window.innerWidth <= 1040;
      $("sidebar-backdrop").classList.toggle("hidden", !(open && isOverlay));
    };
    if (window.innerWidth <= 1040) {
      setDrawerOpen(false);
    }
    window.addEventListener("resize", () => {
      if (window.innerWidth <= 1040) {
        setDrawerOpen(false);
      } else {
        $("sidebar-backdrop").classList.add("hidden");
      }
    });
    syncAllUI();
    runValidate();

    // Header actions
    $("btn-toggle-sidebar").addEventListener("click", () => {
      const willOpen = $("sidebar").classList.contains("collapsed");
      setDrawerOpen(willOpen);
    });
    $("btn-close-sidebar").addEventListener("click", () => setDrawerOpen(false));
    $("sidebar-backdrop").addEventListener("click", () => setDrawerOpen(false));
    $("kpi-span-card").addEventListener("click", () => setDrawerOpen(true));
    $("kpi-ei-card").addEventListener("click", () => setDrawerOpen(true));
    $("btn-theme").addEventListener("click", () => {
      const cur = document.documentElement.getAttribute("data-theme");
      applyTheme(cur === "dark" ? "light" : "dark");
    });

    // Share
    $("btn-share").addEventListener("click", async () => {
      const b64 = btoa(unescape(encodeURIComponent(JSON.stringify(state))));
      const url = `${window.location.origin}${window.location.pathname}?beam=${encodeURIComponent(b64)}`;
      try { await navigator.clipboard.writeText(url); } catch (_) {}
      window.history.replaceState(null, "", `?beam=${encodeURIComponent(b64)}`);
      showToast("Shareable beam link copied!");
    });

    // Direct Reset button
    $("btn-reset-defaults").addEventListener("click", () => {
      if (confirm("Reset beam setup to defaults?")) {
        state = defaultState();
        document.querySelectorAll("[data-preset]").forEach((c) => c.classList.remove("active"));
        syncAllUI();
        markDirty();
        showToast("Reset to default 10 m beam.");
      }
    });

    // Auto-solve toggle
    $("toggle-autosolve").addEventListener("change", (e) => {
      uiPrefs.autoSolve = e.target.checked;
      if (uiPrefs.autoSolve) runValidate();
    });

    // Sidebar inputs
    $("select-units").addEventListener("change", (e) => {
      state.unit_system = e.target.value;
      const u = activeUnits();
      state.rigidity.E = u.default_E;
      state.rigidity.shape_params.width = u.default_rect_b;
      state.rigidity.shape_params.height = u.default_rect_h;
      syncAllUI();
      markDirty();
    });
    $("input-length").addEventListener("input", (e) => {
      state.length = parseFloat(e.target.value);
      markDirty();
      renderSupportsTable();
      renderLoadsTable();
    });

    document.querySelectorAll('input[name="rigidity-mode"]').forEach((r) => {
      r.addEventListener("change", () => {
        state.rigidity.mode = r.value;
        syncRigidityUI();
        markDirty();
      });
    });
    $("input-E").addEventListener("input", (e) => { state.rigidity.E = parseFloat(e.target.value); markDirty(); });
    $("input-zoned-E").addEventListener("input", (e) => { state.rigidity.E = parseFloat(e.target.value); markDirty(); });
    $("input-constant-ei").addEventListener("input", (e) => { state.rigidity.constant_ei = parseFloat(e.target.value); markDirty(); });
    $("select-shape").addEventListener("change", (e) => { state.rigidity.shape = e.target.value; renderShapeParams(); markDirty(); });
    $("select-zoned-type").addEventListener("change", (e) => { state.rigidity.zoned_type = e.target.value; renderZonesTable(); markDirty(); });
    $("btn-add-zone").addEventListener("click", () => {
      const last = state.rigidity.zones[state.rigidity.zones.length - 1];
      const start = last ? last.end : 0;
      state.rigidity.zones.push({ start, end: state.length, value: 1 });
      renderZonesTable();
      markDirty();
    });

    // Presets & Practice
    document.querySelectorAll("[data-preset]").forEach((btn) => {
      btn.addEventListener("click", () => applyPreset(btn.dataset.preset));
    });
    document.querySelectorAll(".diff-btn").forEach((b) => {
      b.addEventListener("click", () => {
        document.querySelectorAll(".diff-btn").forEach((x) => x.classList.remove("active"));
        b.classList.add("active");
        uiPrefs.practiceDifficulty = b.dataset.diff;
      });
    });
    $("btn-generate-practice").addEventListener("click", async () => {
      const res = await fetch(`/api/practice?difficulty=${uiPrefs.practiceDifficulty}&unit_system=${state.unit_system}`);
      if (res.ok) {
        const beam = await res.json();
        state = Object.assign(defaultState(), beam);
        syncAllUI();
        markDirty();
        showToast(`New ${uiPrefs.practiceDifficulty} beam generated!`);
      }
    });

    // Tables & FBD controls
    $("toggle-settlement").addEventListener("change", (e) => {
      state.enable_settlement = e.target.checked;
      renderSupportsTable();
      markDirty();
    });
    $("btn-add-support").addEventListener("click", () => {
      state.supports.push({ type: "roller", x: +(state.length * 0.5).toFixed(2), k: 5000, settlement: 0 });
      renderSupportsTable();
      markDirty();
    });
    $("btn-add-load").addEventListener("click", () => {
      state.loads.push({ type: "point", mag: 50, end_mag: 0, start: +(state.length * 0.5).toFixed(2), end: null, apply_to: "auto" });
      renderLoadsTable();
      markDirty();
    });
    $("btn-fbd-numeric").addEventListener("click", () => {
      uiPrefs.fbdLabelMode = "numeric";
      $("btn-fbd-numeric").classList.add("active");
      $("btn-fbd-letter").classList.remove("active");
      renderLiveFBD();
      if (lastSolved && uiPrefs.activeTab === "diagrams") renderDiagramsTab();
    });
    $("btn-fbd-letter").addEventListener("click", () => {
      uiPrefs.fbdLabelMode = "letter";
      $("btn-fbd-letter").classList.add("active");
      $("btn-fbd-numeric").classList.remove("active");
      renderLiveFBD();
      if (lastSolved && uiPrefs.activeTab === "diagrams") renderDiagramsTab();
    });

    // Solve button + Ctrl+Enter
    $("btn-solve").addEventListener("click", () => solveBeamNow({ silent: false, scroll: true }));
    document.addEventListener("keydown", (e) => {
      if ((e.ctrlKey || e.metaKey) && e.key === "Enter") {
        e.preventDefault();
        solveBeamNow({ silent: false, scroll: true });
      }
    });

    // Results Tabs
    document.querySelectorAll(".tab-btn").forEach((tb) => {
      tb.addEventListener("click", () => {
        document.querySelectorAll(".tab-btn").forEach((x) => x.classList.remove("active"));
        document.querySelectorAll(".tab-panel").forEach((p) => p.classList.remove("active"));
        tb.classList.add("active");
        uiPrefs.activeTab = tb.dataset.tab;
        $(`panel-${uiPrefs.activeTab}`).classList.add("active");
        if (uiPrefs.activeTab === "diagrams" && lastSolved) renderDiagramsTab();
      });
    });

    // Diagram controls
    $("chk-peak-labels").addEventListener("change", (e) => { uiPrefs.peakLabels = e.target.checked; renderDiagramsTab(); });
    $("chk-flip-sfd").addEventListener("change", (e) => { uiPrefs.flipSfd = e.target.checked; renderDiagramsTab(); });
    $("chk-flip-bmd").addEventListener("change", (e) => { uiPrefs.flipBmd = e.target.checked; renderDiagramsTab(); });
    $("chk-interactive-charts").addEventListener("change", (e) => { uiPrefs.interactiveCharts = e.target.checked; renderDiagramsTab(); });
    document.querySelectorAll(".dec-btn").forEach((b) => {
      b.addEventListener("click", () => {
        document.querySelectorAll(".dec-btn").forEach((x) => x.classList.remove("active"));
        b.classList.add("active");
        uiPrefs.decimals = Number(b.dataset.dec);
        renderAllResultTabs();
      });
    });
  }

  document.addEventListener("DOMContentLoaded", init);
})();
