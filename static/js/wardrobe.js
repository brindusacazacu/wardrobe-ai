import { api, askChoice, CATEGORIES, esc, h, itemForm, nav, openSheet, registerSW, shrinkImage, toast } from "./common.js";

nav("wardrobe");
registerSW();

const $ = (id) => document.getElementById(id);
let items = [];
let filter = "all"; // all | <category> | laundry

const FILTERS = [["all", "All"], ...CATEGORIES.map((c) => [c, c[0].toUpperCase() + c.slice(1)]), ["laundry", "🧺 In laundry"]];

function renderFilters() {
  $("filters").innerHTML = "";
  FILTERS.forEach(([key, label]) => {
    const b = h(`<button class="chip ${filter === key ? "on" : ""}">${label}</button>`);
    b.addEventListener("click", () => { filter = key; renderFilters(); renderGrid(); });
    $("filters").append(b);
  });
}

function visible() {
  if (filter === "all") return items;
  if (filter === "laundry") return items.filter((i) => !i.is_clean);
  return items.filter((i) => i.category === filter);
}

function renderGrid() {
  const list = visible();
  const dirty = items.filter((i) => !i.is_clean).length;
  $("count").textContent = `${items.length} items · ${dirty} in laundry`;
  $("grid").innerHTML = "";
  $("empty").classList.toggle("hidden", list.length > 0);
  list.forEach((it) => {
    const tile = h(`<button class="tile ${it.is_clean ? "" : "dirty"}">
      ${it.is_clean ? "" : `<span class="badge">laundry</span>`}
      <img src="${esc(it.cutout_url)}" alt="" loading="lazy">
      <span class="label">${esc([it.color, it.subcategory || it.category].filter(Boolean).join(" "))}</span>
    </button>`);
    tile.addEventListener("click", () => edit(it));
    $("grid").append(tile);
  });
}

function edit(it) {
  const form = itemForm(it);
  const title = [it.color, it.subcategory || it.category].filter(Boolean).join(" ");
  const content = h(`<div class="stack">
    <div class="sheet-head">
      <button class="btn ghost back-btn" data-a="back" aria-label="Back to wardrobe">← Back</button>
      <h2>${esc(title)}</h2>
    </div>
    <img class="sheet-img" src="${esc(it.cutout_url)}" alt="">
    <div class="row" style="justify-content:space-between">
      <span class="muted small">${it.wash_after === 0 ? `Worn ${it.wears_since_wash} time(s) · never needs washing` : `Worn ${it.wears_since_wash} time(s) since last wash`}</span>
      <label class="btn ghost photo-btn" style="position:relative;overflow:hidden">📷 Replace photo
        <input type="file" accept="image/*" style="position:absolute;inset:0;opacity:0;cursor:pointer"></label>
    </div>
    <a class="btn ghost block" data-a="style" href="/?item=${encodeURIComponent(it.id)}">✨ Suggest outfits with this</a>
    <div class="form"></div>
    <button class="btn primary block" data-a="save">Save</button>
    <div class="row">
      <button class="btn ghost grow" data-a="clean">${it.is_clean ? "🧺 Put in laundry" : "✨ Mark as washed"}</button>
      <button class="btn danger" data-a="del">Delete</button>
    </div></div>`);
  content.querySelector(".form").append(form.el);
  const replace = (updated) => { items = items.map((x) => (x.id === updated.id ? updated : x)); renderGrid(); };

  let saved = JSON.stringify(form.values()); // what's stored now; anything different = unsaved changes
  const isDirty = () => JSON.stringify(form.values()) !== saved;
  const saveBtn = content.querySelector("[data-a=save]");
  async function save() {
    saveBtn.disabled = true;
    try {
      const values = form.values();
      replace(await api(`/api/items/${it.id}`, { method: "PATCH", json: values }));
      saved = JSON.stringify(values);
      toast("Saved");
      return true;
    } catch (err) {
      toast(err.message, true);
      return false;
    } finally { saveBtn.disabled = false; }
  }

  const { close, requestClose } = openSheet(content, {
    beforeClose: async () => {
      if (!isDirty()) return true;
      const choice = await askChoice({
        title: "Unsaved changes",
        message: "Your changes to this item will not be saved. Do you want to save them before going back?",
        buttons: [
          { label: "Save changes", value: "save", cls: "primary" },
          { label: "Discard changes", value: "discard", cls: "danger" },
          { label: "Keep editing", value: "stay", cls: "ghost" },
        ],
        cancelValue: "stay",
      });
      if (choice === "save") return save();
      return choice === "discard";
    },
  });
  content.querySelector("[data-a=back]").addEventListener("click", requestClose);

  const photoBtn = content.querySelector(".photo-btn");
  const photoInput = photoBtn.querySelector("input");
  photoInput.addEventListener("change", async () => {
    const file = photoInput.files[0];
    photoInput.value = "";
    if (!file) return;
    const label = photoBtn.firstChild;
    label.textContent = "⏳ Processing… ";
    photoBtn.style.pointerEvents = "none";
    try {
      const fd = new FormData();
      fd.append("file", await shrinkImage(file), "photo.jpg");
      const updated = await api(`/api/items/${it.id}/photo`, { method: "POST", body: fd });
      Object.assign(it, updated);
      content.querySelector(".sheet-img").src = updated.cutout_url;
      replace(updated);
      toast("Photo replaced, tags kept");
    } catch (err) { toast(err.message, true); }
    finally { label.textContent = "📷 Replace photo"; photoBtn.style.pointerEvents = ""; }
  });

  saveBtn.addEventListener("click", async () => { if (await save()) close(); });
  content.querySelector("[data-a=style]").addEventListener("click", async (e) => {
    e.preventDefault();
    const href = e.currentTarget.href; // currentTarget is gone after an await
    if (!it.is_clean) return toast("This piece is in the laundry. Mark it as washed first.", true);
    if (isDirty() && !(await save())) return; // keep the edits (e.g. a corrected category) before using the item
    location.href = href;
  });
  content.querySelector("[data-a=clean]").addEventListener("click", async () => {
    try {
      const updated = it.is_clean
        ? await api(`/api/items/${it.id}`, { method: "PATCH", json: { is_clean: false } })
        : await api(`/api/items/${it.id}/washed`, { method: "POST" });
      replace(updated); requestClose();
    } catch (err) { toast(err.message, true); }
  });
  content.querySelector("[data-a=del]").addEventListener("click", async () => {
    if (!confirm("Delete this item for good?")) return;
    try { await api(`/api/items/${it.id}`, { method: "DELETE" }); items = items.filter((x) => x.id !== it.id); renderGrid(); close(); toast("Deleted"); }
    catch (err) { toast(err.message, true); }
  });
}

$("washAll").addEventListener("click", async () => {
  if (!items.some((i) => !i.is_clean)) return toast("Nothing in the laundry 🎉");
  if (!confirm("Mark everything in the laundry as clean?")) return;
  try {
    const r = await api("/api/laundry/wash-all", { method: "POST" });
    toast(`${r.washed} items are clean again`);
    await load();
  } catch (e) { toast(e.message, true); }
});

async function load() {
  try { items = await api("/api/items"); renderGrid(); }
  catch (e) { $("count").textContent = e.message; }
}

renderFilters();
load();
