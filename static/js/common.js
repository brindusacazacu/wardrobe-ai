// Shared helpers: API calls, toast, bottom nav, item edit form, service worker.

export const CATEGORIES = ["top", "bottom", "dress", "outerwear", "shoes", "legwear", "accessory"];
export const STYLES = ["casual", "office", "sport", "elegant"];
export const PATTERNS = ["solid", "striped", "checked", "dotted", "floral", "print", "other"];
// wears before washing, by category (shoes & coats are rarely washed)
export const WASH_AFTER = { shoes: 15, outerwear: 10, bottom: 5, accessory: 0, legwear: 1 }; // 0 = never
export const washAfterFor = (cat) => WASH_AFTER[cat] ?? 2; // 0 = never

export async function api(path, opts = {}) {
  const init = { ...opts, headers: { ...(opts.headers || {}) } };
  if (opts.json !== undefined) {
    init.body = JSON.stringify(opts.json);
    init.headers["Content-Type"] = "application/json";
    init.method = init.method || "POST";
    delete init.json;
  }
  let res;
  try {
    res = await fetch(path, init);
  } catch {
    throw new Error("No connection. Check your internet and try again.");
  }
  if (res.status === 401 && !path.endsWith("/login")) {
    location.href = "/login";
    throw new Error("Please log in");
  }
  const data = await res.json().catch(() => ({}));
  if (!res.ok) {
    if (!data.detail && [502, 503, 504].includes(res.status)) {
      // came from the hosting platform, not the app: server restarting (new version) or waking up
      throw new Error("The server is restarting or waking up. Wait a few seconds, then tap Retry.");
    }
    const err = new Error(data.detail || `Error ${res.status}`);
    err.status = res.status;
    err.fetch = data.fetch; // 428: weather requests the phone has to make (see apiWeather)
    throw err;
  }
  return data;
}

/** One Open-Meteo request asked for by the server, made from the phone. */
async function openMeteo({ url, params }) {
  const q = new URLSearchParams(Object.entries(params).map(([k, v]) => [k, String(v)]));
  const res = await fetch(`${url}?${q}`);
  const body = await res.json().catch(() => ({}));
  if (!res.ok && !body.reason) throw new Error(`Weather service error ${res.status}`);
  return body; // an Open-Meteo error ({error, reason}) is passed on: the server words it for the user
}

/**
 * POST `json` to an endpoint that needs the weather. Open-Meteo limits requests per IP and the server's IP
 * is shared with many other apps, so the phone fetches the weather itself: the server answers 428 with the
 * requests it needs, the phone makes them and sends the call again with the answers.
 * If the phone can't reach Open-Meteo, the server fetches it as before.
 */
export async function apiWeather(path, json) {
  const fetched = [];
  for (let round = 0; round < 6; round++) {
    try {
      return await api(path, { json: { ...json, fetched } });
    } catch (e) {
      if (e.status !== 428 || !e.fetch?.length) throw e;
      try {
        for (const r of e.fetch) fetched.push({ ...r, body: await openMeteo(r) });
      } catch {
        return api(path, { json }); // no direct connection to the weather service: let the server try
      }
    }
  }
  throw new Error("Could not get the weather. Please try again.");
}

export function esc(s) {
  return String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
}

export function h(html) {
  const t = document.createElement("template");
  t.innerHTML = html.trim();
  return t.content.firstElementChild;
}

let toastTimer;
export function toast(msg, isError = false) {
  document.querySelector(".toast")?.remove();
  const el = h(`<div class="toast ${isError ? "err" : ""}" role="status">${esc(msg)}</div>`);
  document.body.append(el);
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => el.remove(), isError ? 5000 : 2800);
}

const ICONS = {
  today: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="M8 3l-4 3 2 4 2-1v12h8V9l2 1 2-4-4-3c-.5 1.5-2 2.5-4 2.5S8.5 4.5 8 3z"/></svg>',
  wardrobe: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><rect x="4" y="3" width="16" height="18" rx="2"/><path d="M12 3v18M10 11v2M14 11v2"/></svg>',
  trip: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><rect x="3" y="7" width="18" height="13" rx="2"/><path d="M9 7V5a2 2 0 012-2h2a2 2 0 012 2v2M8 7v13M16 7v13"/></svg>',
  add: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="M3 8a2 2 0 012-2h2l2-2h6l2 2h2a2 2 0 012 2v10a2 2 0 01-2 2H5a2 2 0 01-2-2z"/><circle cx="12" cy="13" r="3.5"/></svg>',
};

export function nav(active) {
  const link = (href, key, label) =>
    `<a href="${href}" class="${active === key ? "active" : ""}" aria-label="${label}">${ICONS[key]}<span>${label}</span></a>`;
  document.body.append(h(`<nav class="tabs">${link("/", "today", "Today")}${link("/trip", "trip", "Trip")}${link("/wardrobe", "wardrobe", "Wardrobe")}${link("/add", "add", "Add")}</nav>`));
}

export function registerSW() {
  if ("serviceWorker" in navigator) navigator.serviceWorker.register("/sw.js").catch(() => {});
}

/** Editable item form. Returns { el, values() }. */
export function itemForm(v = {}) {
  const opt = (list, cur) => list.map((x) => `<option value="${x}" ${x === cur ? "selected" : ""}>${x}</option>`).join("");
  const styles = v.styles || ["casual"];
  const el = h(`
    <div class="form-grid">
      <label class="field"><span>Category</span><select name="category">${opt(CATEGORIES, v.category || "top")}</select></label>
      <label class="field"><span>Type</span><input name="subcategory" value="${esc(v.subcategory)}" placeholder="e.g. jeans"></label>
      <label class="field"><span>Color</span><input name="color" value="${esc(v.color)}" placeholder="e.g. navy"></label>
      <label class="field"><span>Pattern</span><select name="pattern">${opt(PATTERNS, v.pattern || "solid")}</select></label>
      <label class="field full"><span>Warmth: <b class="wv">${v.warmth_level || 3}</b> / 5 <span class="muted">(1 summer · 5 winter)</span></span>
        <input type="range" name="warmth_level" min="1" max="5" value="${v.warmth_level || 3}"></label>
      <div class="field full"><span class="muted small">Style</span>
        <div class="chips" style="margin-top:4px">${STYLES.map((s) => `<button type="button" class="chip ${styles.includes(s) ? "on" : ""}" data-style="${s}">${s}</button>`).join("")}</div>
      </div>
      <label class="check"><input type="checkbox" name="waterproof" ${v.waterproof ? "checked" : ""}> Waterproof</label>
      <div class="field"><span>Wash after (wears)</span>
        <div class="row"><input type="number" name="wash_after" min="1" max="30" class="grow" inputmode="numeric">
          <label class="check small"><input type="checkbox" name="wash_never"> Never</label></div></div>
      <label class="field full"><span>Notes</span><input name="notes" value="${esc(v.notes)}" placeholder="fabric, fit…"></label>
    </div>`);
  el.querySelector("[name=warmth_level]").addEventListener("input", (e) => (el.querySelector(".wv").textContent = e.target.value));
  el.querySelectorAll("[data-style]").forEach((b) => b.addEventListener("click", () => b.classList.toggle("on")));
  // when the category changes, update "wash after" too – unless it was set by hand
  const cat = el.querySelector("[name=category]");
  const wash = el.querySelector("[name=wash_after]");
  const never = el.querySelector("[name=wash_never]");
  const setWash = (n) => {
    never.checked = n === 0;
    wash.disabled = n === 0;
    wash.value = n === 0 ? "" : n;
    wash.placeholder = n === 0 ? "never" : "";
  };
  setWash(v.wash_after ?? washAfterFor(v.category || "top"));
  let washTouched = false;
  wash.addEventListener("input", () => (washTouched = true));
  never.addEventListener("change", () => {
    washTouched = true;
    setWash(never.checked ? 0 : (washAfterFor(cat.value) || 2));
  });
  cat.addEventListener("change", () => { if (!washTouched) setWash(washAfterFor(cat.value)); });
  const values = () => {
    const f = (n) => el.querySelector(`[name=${n}]`);
    const st = [...el.querySelectorAll("[data-style].on")].map((b) => b.dataset.style);
    return {
      category: f("category").value,
      subcategory: f("subcategory").value.trim(),
      color: f("color").value.trim(),
      pattern: f("pattern").value,
      warmth_level: Number(f("warmth_level").value),
      styles: st.length ? st : ["casual"],
      waterproof: f("waterproof").checked,
      wash_after: f("wash_never").checked ? 0 : Math.min(30, Math.max(1, Number(f("wash_after").value) || 2)),
      notes: f("notes").value.trim(),
    };
  };
  return { el, values };
}

/**
 * Bottom sheet. Returns { close, requestClose }.
 * - close(): closes immediately.
 * - requestClose(): asks `beforeClose()` first (return false to stay open). Used by the Back button,
 *   tapping outside the sheet, and the phone's own back button/gesture.
 */
export function openSheet(content, { beforeClose } = {}) {
  const bg = h(`<div class="sheet-bg"><div class="sheet" role="dialog" aria-modal="true"></div></div>`);
  bg.querySelector(".sheet").append(content);
  let open = true;
  let busy = false;

  // the phone's back button closes the sheet instead of leaving the page
  history.pushState({ sheet: true }, "");
  const onPop = () => {
    if (!open) return;
    history.pushState({ sheet: true }, ""); // stay on the page until we decide
    requestClose();
  };
  window.addEventListener("popstate", onPop);

  const close = () => {
    if (!open) return;
    open = false;
    window.removeEventListener("popstate", onPop);
    bg.remove();
    if (history.state?.sheet) history.back();
  };
  const requestClose = async () => {
    if (busy || !open) return;
    busy = true;
    try {
      if (!beforeClose || (await beforeClose()) !== false) close();
    } finally { busy = false; }
  };
  bg.addEventListener("click", (e) => { if (e.target === bg) requestClose(); });
  document.body.append(bg);
  return { close, requestClose };
}

/** Small modal with buttons. Resolves with the chosen button's value (or `cancelValue`). */
export function askChoice({ title, message, buttons, cancelValue = null }) {
  return new Promise((resolve) => {
    const bg = h(`<div class="dialog-bg"><div class="dialog" role="alertdialog" aria-modal="true">
      <h3>${esc(title)}</h3><p>${esc(message)}</p><div class="stack"></div></div></div>`);
    const done = (v) => { bg.remove(); document.removeEventListener("keydown", onKey); resolve(v); };
    const onKey = (e) => { if (e.key === "Escape") done(cancelValue); };
    buttons.forEach((b) => {
      const btn = h(`<button class="btn ${b.cls || ""}">${esc(b.label)}</button>`);
      btn.addEventListener("click", () => done(b.value));
      bg.querySelector(".stack").append(btn);
    });
    bg.addEventListener("click", (e) => { if (e.target === bg) done(cancelValue); });
    document.addEventListener("keydown", onKey);
    document.body.append(bg);
    bg.querySelector(".btn")?.focus();
  });
}

/** Downscale a camera photo in the browser before upload (also converts HEIC on iPhone). */
export async function shrinkImage(file, maxSide = 1600) {
  // decoding can fail for a moment right after a camera shot, so try a few times
  for (let i = 0; i < 3; i++) {
    try {
      const bmp = await createImageBitmap(file, { imageOrientation: "from-image" });
      const scale = Math.min(1, maxSide / Math.max(bmp.width, bmp.height));
      const c = document.createElement("canvas");
      c.width = Math.round(bmp.width * scale);
      c.height = Math.round(bmp.height * scale);
      c.getContext("2d").drawImage(bmp, 0, 0, c.width, c.height);
      bmp.close?.();
      const blob = await new Promise((r) => c.toBlob(r, "image/jpeg", 0.88));
      if (blob) return blob;
    } catch { /* try again */ }
    await new Promise((r) => setTimeout(r, 500 * (i + 1)));
  }
  return file; // let the server handle it
}
