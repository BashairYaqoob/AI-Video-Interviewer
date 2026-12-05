// Shared UI helpers: a safe DOM builder, API calls, toasts, confirm dialogs, formatting and icons.
// Text always goes in with textContent (never innerHTML), so candidate answers can't inject markup.

export const $ = (sel, root = document) => root.querySelector(sel);
export const $$ = (sel, root = document) => [...root.querySelectorAll(sel)];

export function el(tag, attrs = {}, ...children) {
  const node = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs || {})) {
    if (v === false || v == null) continue;
    if (k === "class") node.className = v;
    else if (k === "style" && typeof v === "object") Object.assign(node.style, v);
    else if (k === "dataset") Object.assign(node.dataset, v);
    else if (k.startsWith("on") && typeof v === "function") node.addEventListener(k.slice(2), v);
    else if (k === "html") node.append(svg(v));
    else node.setAttribute(k, v === true ? "" : v);
  }
  for (const c of children.flat(Infinity)) if (c != null && c !== false) node.append(c instanceof Node ? c : document.createTextNode(String(c)));
  return node;
}

// Icons are fixed strings in this file, never user data.
const ICONS = {
  check: '<path d="M4 12.5 9 17.5 20 6.5" stroke="currentColor" stroke-width="2.2" fill="none" stroke-linecap="round" stroke-linejoin="round"/>',
  alert: '<path d="M12 4 2.5 20h19L12 4Z" stroke="currentColor" stroke-width="2" fill="none" stroke-linejoin="round"/><path d="M12 10v4.5M12 17.2v.3" stroke="currentColor" stroke-width="2" stroke-linecap="round"/>',
  x: '<path d="M6 6l12 12M18 6 6 18" stroke="currentColor" stroke-width="2.2" stroke-linecap="round"/>',
  dash: '<path d="M6 12h12" stroke="currentColor" stroke-width="2.4" stroke-linecap="round"/>',
  clock: '<circle cx="12" cy="12" r="8.5" stroke="currentColor" stroke-width="2" fill="none"/><path d="M12 7.5V12l3 2" stroke="currentColor" stroke-width="2" fill="none" stroke-linecap="round"/>',
  dot: '<circle cx="12" cy="12" r="5" fill="currentColor"/>',
  mic: '<rect x="9" y="3" width="6" height="11" rx="3" stroke="currentColor" stroke-width="2" fill="none"/><path d="M5 11a7 7 0 0 0 14 0M12 18v3" stroke="currentColor" stroke-width="2" fill="none" stroke-linecap="round"/>',
  micOff: '<path d="M9 9V6a3 3 0 0 1 5.8-1M15 11v.5a3 3 0 0 1-4.6 2.5M5 11a7 7 0 0 0 11.4 5.4M19 11a7 7 0 0 1-.4 2.4M12 18v3M3 3l18 18" stroke="currentColor" stroke-width="2" fill="none" stroke-linecap="round"/>',
  cam: '<rect x="3" y="6" width="13" height="12" rx="2" stroke="currentColor" stroke-width="2" fill="none"/><path d="m16 10 5-3v10l-5-3z" stroke="currentColor" stroke-width="2" fill="none" stroke-linejoin="round"/>',
  camOff: '<path d="M16 16v1a1 1 0 0 1-1 1H4a1 1 0 0 1-1-1V7a1 1 0 0 1 1-1h2M10 6h5a1 1 0 0 1 1 1v3l5-3v10M3 3l18 18" stroke="currentColor" stroke-width="2" fill="none" stroke-linecap="round" stroke-linejoin="round"/>',
  captions: '<rect x="3" y="5" width="18" height="14" rx="2" stroke="currentColor" stroke-width="2" fill="none"/><path d="M7 13h4M13 13h4M7 16h7" stroke="currentColor" stroke-width="2" stroke-linecap="round"/>',
  repeat: '<path d="M4 12a8 8 0 1 0 3-6.2M4 4v4h4" stroke="currentColor" stroke-width="2" fill="none" stroke-linecap="round" stroke-linejoin="round"/>',
  pause: '<circle cx="12" cy="12" r="8.5" stroke="currentColor" stroke-width="2" fill="none"/><path d="M12 7.5V12l3 2" stroke="currentColor" stroke-width="2" fill="none" stroke-linecap="round"/>',
  phone: '<path d="M4.5 14.5c4.5-4 10.5-4 15 0l-1.8 2.6-3.3-1.1v-2.4c-1.6-.5-3.2-.5-4.8 0V16l-3.3 1.1z" fill="currentColor"/>',
  rec: '<circle cx="12" cy="12" r="6" fill="currentColor"/>',
  code: '<path d="m8 7-5 5 5 5M16 7l5 5-5 5" stroke="currentColor" stroke-width="2" fill="none" stroke-linecap="round" stroke-linejoin="round"/>',
  file: '<path d="M7 3h7l4 4v14H7z" stroke="currentColor" stroke-width="2" fill="none" stroke-linejoin="round"/><path d="M14 3v4h4" stroke="currentColor" stroke-width="2" fill="none"/>',
  download: '<path d="M12 4v11m0 0-4.5-4.5M12 15l4.5-4.5M5 19h14" stroke="currentColor" stroke-width="2" fill="none" stroke-linecap="round" stroke-linejoin="round"/>',
  copy: '<rect x="8" y="8" width="12" height="12" rx="2" stroke="currentColor" stroke-width="2" fill="none"/><path d="M16 8V5a1 1 0 0 0-1-1H5a1 1 0 0 0-1 1v10a1 1 0 0 0 1 1h3" stroke="currentColor" stroke-width="2" fill="none"/>',
  external: '<path d="M14 4h6v6M20 4l-9 9M18 14v5a1 1 0 0 1-1 1H5a1 1 0 0 1-1-1V7a1 1 0 0 1 1-1h5" stroke="currentColor" stroke-width="2" fill="none" stroke-linecap="round" stroke-linejoin="round"/>',
  up: '<path d="m6 15 6-6 6 6" stroke="currentColor" stroke-width="2.2" fill="none" stroke-linecap="round" stroke-linejoin="round"/>',
  down: '<path d="m6 9 6 6 6-6" stroke="currentColor" stroke-width="2.2" fill="none" stroke-linecap="round" stroke-linejoin="round"/>',
  grip: '<g fill="currentColor"><circle cx="9" cy="6" r="1.6"/><circle cx="15" cy="6" r="1.6"/><circle cx="9" cy="12" r="1.6"/><circle cx="15" cy="12" r="1.6"/><circle cx="9" cy="18" r="1.6"/><circle cx="15" cy="18" r="1.6"/></g>',
  plus: '<path d="M12 5v14M5 12h14" stroke="currentColor" stroke-width="2.2" stroke-linecap="round"/>',
  search: '<circle cx="11" cy="11" r="6.5" stroke="currentColor" stroke-width="2" fill="none"/><path d="m16 16 4.5 4.5" stroke="currentColor" stroke-width="2" stroke-linecap="round"/>',
  home: '<path d="M4 11 12 4l8 7v9h-5v-6H9v6H4z" stroke="currentColor" stroke-width="2" fill="none" stroke-linejoin="round"/>',
  card: '<rect x="4" y="3" width="16" height="18" rx="2" stroke="currentColor" stroke-width="2" fill="none"/><path d="M8 8h8M8 12h8M8 16h5" stroke="currentColor" stroke-width="2" stroke-linecap="round"/>',
  compare: '<path d="M7 20V9M12 20V4M17 20v-8" stroke="currentColor" stroke-width="2.4" stroke-linecap="round"/>',
  eye: '<path d="M2.5 12S6 5.5 12 5.5 21.5 12 21.5 12 18 18.5 12 18.5 2.5 12 2.5 12Z" stroke="currentColor" stroke-width="2" fill="none"/><circle cx="12" cy="12" r="3" stroke="currentColor" stroke-width="2" fill="none"/>',
  volume: '<path d="M4 9.5h3.5L12 5.5v13l-4.5-4H4z" stroke="currentColor" stroke-width="2" fill="none" stroke-linejoin="round"/><path d="M15.5 9a4 4 0 0 1 0 6M18 6.5a7.5 7.5 0 0 1 0 11" stroke="currentColor" stroke-width="2" fill="none" stroke-linecap="round"/>',
  headphones: '<path d="M4 15v-3a8 8 0 0 1 16 0v3" stroke="currentColor" stroke-width="2" fill="none"/><rect x="3" y="14" width="4.5" height="6.5" rx="1.5" stroke="currentColor" stroke-width="2" fill="none"/><rect x="16.5" y="14" width="4.5" height="6.5" rx="1.5" stroke="currentColor" stroke-width="2" fill="none"/>',
  wifi: '<path d="M2.5 9a14 14 0 0 1 19 0M5.5 12.3a9.5 9.5 0 0 1 13 0M8.6 15.6a5 5 0 0 1 6.8 0" stroke="currentColor" stroke-width="2" fill="none" stroke-linecap="round"/><circle cx="12" cy="19" r="1.4" fill="currentColor"/>',
  menu: '<path d="M4 7h16M4 12h16M4 17h16" stroke="currentColor" stroke-width="2" stroke-linecap="round"/>',
  github: '<path d="M12 2.5a9.5 9.5 0 0 0-3 18.5c.5.1.7-.2.7-.5v-1.7c-2.7.6-3.2-1.2-3.2-1.2-.5-1.1-1.1-1.4-1.1-1.4-.9-.6.1-.6.1-.6 1 .1 1.5 1 1.5 1 .9 1.5 2.3 1.1 2.9.8.1-.6.3-1.1.6-1.3-2.1-.2-4.4-1.1-4.4-4.7 0-1 .4-1.9 1-2.6-.1-.2-.4-1.2.1-2.5 0 0 .8-.3 2.6 1a9 9 0 0 1 4.8 0c1.8-1.3 2.6-1 2.6-1 .5 1.3.2 2.3.1 2.5.6.7 1 1.5 1 2.6 0 3.7-2.3 4.5-4.4 4.7.3.3.6.9.6 1.8v2.6c0 .3.2.6.7.5A9.5 9.5 0 0 0 12 2.5Z" fill="currentColor"/>',
};
export function svg(name, size) {
  const s = document.createElementNS("http://www.w3.org/2000/svg", "svg");
  s.setAttribute("viewBox", "0 0 24 24");
  s.setAttribute("aria-hidden", "true");
  if (size) { s.setAttribute("width", size); s.setAttribute("height", size); }
  s.innerHTML = ICONS[name] || "";
  return s;
}
export const icon = svg;

export const BRAND_SVG = '<svg viewBox="0 0 44 44" aria-hidden="true"><rect width="44" height="44" rx="10" fill="#492B52"/><path d="M14 12h15v4.2H18.8v4.6h8.6V25h-8.6v8H14z" fill="#EEE9F7"/><circle cx="33" cy="12" r="5" fill="#8871C5"/></svg>';
export function brand(href = "/", suffix = "") {
  const a = el("a", { class: "brand", href });
  a.insertAdjacentHTML("afterbegin", BRAND_SVG);
  a.append("FirstRound");
  if (suffix) a.append(el("span", { class: "brand-suffix" }, suffix));
  return a;
}

// ---------------------------------------------------------------- API
export async function api(path, opts = {}) {
  const res = await fetch(path, opts);
  const isJson = res.headers.get("content-type")?.includes("json");
  const body = isJson ? await res.json() : null;
  if (!res.ok) {
    const err = new Error(body?.detail || `${res.status} ${res.statusText}`);
    err.status = res.status;
    throw err;
  }
  return body;
}
export const postJSON = (path, data) => api(path, { method: "POST", headers: { "content-type": "application/json" }, body: JSON.stringify(data) });

// ---------------------------------------------------------------- feedback
function toastRegion() {
  let r = document.getElementById("toasts");
  if (!r) { r = el("div", { id: "toasts", class: "toast-region", role: "status", "aria-live": "polite" }); document.body.append(r); }
  return r;
}
export function toast(text, { error = false, ms = 4500 } = {}) {
  const t = el("div", { class: `toast${error ? " error" : ""}` }, svg(error ? "alert" : "check", 18), el("span", {}, text));
  toastRegion().append(t);
  setTimeout(() => t.remove(), ms);
}

export function confirmDialog({ title, body = "", confirm = "Confirm", cancel = "Cancel", danger = false, input = null }) {
  return new Promise((resolve) => {
    const field = input ? el("textarea", { class: "input", rows: 3, placeholder: input.placeholder || "", "aria-label": input.label || title }) : null;
    const ok = el("button", { class: `btn ${danger ? "btn-danger" : "btn-primary"}`, value: "ok" }, confirm);
    const dlg = el("dialog", { class: "modal", "aria-labelledby": "dlg-title" },
      el("form", { method: "dialog" },
        el("div", { class: "modal-body" }, el("h2", { id: "dlg-title", style: { fontSize: "20px" } }, title),
          body ? el("p", { class: "muted" }, body) : null, field),
        el("div", { class: "modal-actions" }, el("button", { class: "btn", value: "cancel" }, cancel), ok)));
    dlg.addEventListener("close", () => {
      const yes = dlg.returnValue === "ok";
      dlg.remove();
      resolve(input ? (yes ? field.value : null) : yes);
    });
    ok.addEventListener("click", (e) => {
      if (input?.required && !field.value.trim()) { e.preventDefault(); field.focus(); field.setAttribute("aria-invalid", "true"); }
    });
    document.body.append(dlg);
    dlg.showModal();
    (field || ok).focus();
  });
}

// ---------------------------------------------------------------- formatting
export function clock(ms) {
  const s = Math.max(0, Math.floor((ms || 0) / 1000));
  return `${String(Math.floor(s / 60)).padStart(2, "0")}:${String(s % 60).padStart(2, "0")}`;
}
export function duration(seconds) {
  const m = Math.floor((seconds || 0) / 60), s = (seconds || 0) % 60;
  return m ? `${m} min ${s} s` : `${s} s`;
}
export function shortDate(iso) {
  if (!iso) return "";
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return iso.slice(0, 10);
  return d.toLocaleDateString(undefined, { day: "numeric", month: "short", year: d.getFullYear() === new Date().getFullYear() ? undefined : "numeric" });
}
export function relTime(iso) {
  if (!iso) return "";
  const diff = (Date.now() - new Date(iso).getTime()) / 1000;
  if (diff < 60) return "just now";
  if (diff < 3600) return `${Math.floor(diff / 60)} min ago`;
  if (diff < 86400) return `${Math.floor(diff / 3600)} h ago`;
  return shortDate(iso);
}
export const firstName = (name) => (name || "").split(/[\s(]/)[0] || "there";
export function initials(name) {
  const parts = (name || "?").replace(/\(.*\)/, "").trim().split(/\s+/);
  return ((parts[0]?.[0] || "") + (parts.length > 1 ? parts.at(-1)[0] : "")).toUpperCase() || "?";
}

export const RECOMMENDATION = {
  hire: { label: "Hire", icon: "check" },
  borderline: { label: "Borderline", icon: "dash" },
  no_hire: { label: "No hire", icon: "x" },
};
export function recBadge(rec) {
  const r = RECOMMENDATION[rec];
  if (!r) return el("span", { class: "muted" }, "Not scored");
  return el("span", { class: `badge badge-${rec}` }, svg(r.icon), r.label);
}

export const STATUS = {
  prepping: { label: "Preparing", cls: "", icon: "clock" },
  awaiting_review: { label: "Plan to review", cls: "badge-warning", icon: "alert" },
  approved: { label: "Ready to interview", cls: "badge-lavender", icon: "check" },
  rejected: { label: "Regenerating", cls: "", icon: "repeat" },
  in_progress: { label: "Live now", cls: "badge-plum", icon: "dot" },
  completed: { label: "Scoring", cls: "", icon: "clock" },
  scored: { label: "Scored", cls: "badge-success", icon: "check" },
  failed: { label: "Prep failed", cls: "badge-danger", icon: "x" },
};
export function statusBadge(status) {
  const s = STATUS[status] || { label: status || "Unknown", cls: "", icon: "dot" };
  return el("span", { class: `badge ${s.cls}` }, svg(s.icon), s.label);
}

export const SOURCE_LABEL = { github: "GitHub", resume: "Resume", jd: "Job description", scenario: "Scenario" };
export function sourceChip(source) {
  return el("span", { class: `chip${source === "github" ? " chip-github" : ""}` }, source === "github" ? svg("code", 12) : null, SOURCE_LABEL[source] || source);
}
export function segs(score, max = 5) {
  return el("span", { class: "segs", role: "img", "aria-label": `${score} out of ${max}` },
    Array.from({ length: max }, (_, i) => el("i", { class: i < score ? "on" : "" })));
}
