// Outfit card (collage, pack, "wear", edit) shared by the Today and Trip pages.
import { api, askChoice, esc, h, openSheet, toast } from "./common.js";

export function collage(items) {
  const main = items.filter((i) => ["top", "dress", "bottom", "shoes"].includes(i.category));
  const side = items.filter((i) => ["outerwear", "legwear", "accessory"].includes(i.category));
  const img = (i) => `<img src="${esc(i.cutout_url)}" class="${i.category}" alt="${esc(i.subcategory || i.category)}" loading="lazy">`;
  return `<div class="collage"><div class="main">${main.map(img).join("")}</div><div class="side">${side.map(img).join("")}</div></div>`;
}

/**
 * o: outfit from the API. Options:
 * - onChange(): called after o changes (worn, edited): save it
 * - kicker: small label above the name (e.g. "Evening")
 * - wearLabel: text of the wear button; canWear: false disables it (e.g. a future trip day)
 * - pick: for a day ahead, the button picks the outfit for that day instead of wearing it:
 *   { picked, label, pickedLabel, onToggle() } (onToggle returns whether it is picked now)
 * - editable: show "Edit" to swap, add or remove pieces (until the outfit is worn)
 */
export function outfitCard(o, options = {}) {
  const { onChange = () => {}, kicker = "", wearLabel = "👕 Wear this today", canWear = true, pick = null,
          editable = false } = options;
  const label = kicker || (o.edited ? "✏️ Edited" : "");
  const card = h(`<article class="card outfit">
      ${label ? `<span class="kicker">${esc(label)}</span>` : ""}
      <h3>${esc(o.name)}</h3>
      <div class="visual">${collage(o.items)}</div>
      <p>${esc(o.explanation)}</p>
      ${o.pack?.length ? `<div class="pack"><span class="small muted">🎒 Pack</span>${o.pack.map((i) =>
        `<img src="${esc(i.cutout_url)}" alt="${esc(i.subcategory || i.category)}" title="${esc(i.subcategory || i.category)}">`).join("")}</div>` : ""}
      <div class="actions">
        <button class="btn primary" data-act="wear">${o.worn ? "✓ Wearing it" : esc(wearLabel)}</button>
        ${editable && !o.worn ? `<button class="btn ghost" data-act="edit">✏️ Edit</button>` : ""}
      </div></article>`);

  card.querySelector("[data-act=edit]")?.addEventListener("click", () => editOutfit(o, () => {
    onChange();
    card.replaceWith(outfitCard(o, options));
  }));

  const wear = card.querySelector("[data-act=wear]");
  if (pick) {
    const show = (on) => {
      wear.textContent = on ? pick.pickedLabel : pick.label;
      wear.classList.toggle("primary", !on);
      wear.classList.toggle("ghost", on);
    };
    show(pick.picked);
    wear.addEventListener("click", () => show(pick.onToggle()));
    return card;
  }
  if (o.worn || !canWear) wear.disabled = true;
  wear.addEventListener("click", async () => {
    wear.disabled = true;
    try {
      const r = await api(`/api/outfits/${o.id}/wear`, { method: "POST" });
      o.worn = true;
      onChange();
      card.querySelector("[data-act=edit]")?.remove(); // a worn outfit can't change any more
      wear.textContent = "✓ Wearing it";
      toast(r.now_in_laundry?.length ? `Enjoy! To the laundry after today: ${r.now_in_laundry.join(", ")}` : "Enjoy your day!");
    } catch (e) { wear.disabled = false; toast(e.message, true); }
  });
  return card;
}

// ---------- edit ----------

const CATS = [["top", "Top"], ["bottom", "Bottom"], ["dress", "Dress"], ["outerwear", "Coat / jacket"],
  ["shoes", "Shoes"], ["legwear", "Tights / socks"], ["accessory", "Accessory"]];
const itemName = (i) => [i.color, i.subcategory || i.category].filter(Boolean).join(" ");
const ORDER = Object.fromEntries(CATS.map(([c], n) => [c, n]));

let wardrobe = null; // clean items, loaded once per page
async function cleanItems() {
  wardrobe ??= api("/api/items?clean=true").catch((e) => { wardrobe = null; throw e; });
  return wardrobe;
}

/** Sheet to swap, add or remove pieces; onSaved() after the server accepted the new outfit. */
async function editOutfit(o, onSaved) {
  let clean;
  try { clean = await cleanItems(); } catch (e) { return toast(e.message, true); }
  let pieces = [...o.items];
  let picker = null; // {swap: index} or {add: category}: which list of alternatives is open
  const startIds = o.items.map((i) => i.id).sort().join();
  const changed = () => pieces.map((i) => i.id).sort().join() !== startIds;

  const content = h(`<div class="stack">
    <div class="sheet-head">
      <button class="btn ghost back-btn" data-a="back" aria-label="Back to the outfits">← Back</button>
      <h2>Edit “${esc(o.name)}”</h2>
    </div>
    <p class="muted small" style="margin:0">Tap a piece to swap it, × to take it off.</p>
    <div class="edit-list"></div>
    <div><span class="muted small">Add a piece</span><div class="chips edit-add" style="margin-top:6px"></div></div>
    <div class="add-picker"></div>
    <button class="btn primary block" data-a="save">Save outfit</button>
  </div>`);

  function choices(cat, current) {
    const used = new Set(pieces.map((i) => i.id));
    const list = clean.filter((i) => i.category === cat && (!used.has(i.id) || i.id === current));
    if (!list.length) return h(`<p class="muted small picker">No other clean ${esc(cat)} in your wardrobe.</p>`);
    const strip = h(`<div class="picker"></div>`);
    list.forEach((it) => {
      const b = h(`<button type="button" class="pick-tile ${it.id === current ? "on" : ""}">
        <img src="${esc(it.cutout_url)}" alt="" loading="lazy"><span>${esc(itemName(it))}</span></button>`);
      b.addEventListener("click", () => {
        if (picker.swap !== undefined) pieces[picker.swap] = it;
        else pieces.push(it);
        pieces.sort((a, b2) => ORDER[a.category] - ORDER[b2.category]);
        picker = null;
        render();
      });
      strip.append(b);
    });
    return strip;
  }

  function render() {
    const list = content.querySelector(".edit-list");
    list.innerHTML = "";
    pieces.forEach((it, n) => {
      const row = h(`<div class="edit-row ${picker?.swap === n ? "open" : ""}">
        <button type="button" class="edit-piece"><img src="${esc(it.cutout_url)}" alt="">
          <span><b>${esc(itemName(it))}</b><small class="muted">${esc(it.category)} · tap to swap</small></span></button>
        <button type="button" class="icon-btn" aria-label="Take off ${esc(itemName(it))}">×</button></div>`);
      const [swap, remove] = row.children;
      swap.addEventListener("click", () => { picker = picker?.swap === n ? null : { swap: n }; render(); });
      remove.addEventListener("click", () => { pieces.splice(n, 1); picker = null; render(); });
      list.append(row);
      if (picker?.swap === n) list.append(choices(it.category, it.id));
    });

    const add = content.querySelector(".edit-add");
    add.innerHTML = "";
    CATS.forEach(([cat, name]) => {
      const b = h(`<button type="button" class="chip ${picker?.add === cat ? "on" : ""}">+ ${name}</button>`);
      b.addEventListener("click", () => { picker = picker?.add === cat ? null : { add: cat }; render(); });
      add.append(b);
    });
    const addPicker = content.querySelector(".add-picker");
    addPicker.innerHTML = "";
    if (picker?.add) addPicker.append(choices(picker.add, null));
  }

  const saveBtn = content.querySelector("[data-a=save]");
  async function save() {
    if (!changed()) return true;
    saveBtn.disabled = true;
    try {
      const r = await api(`/api/outfits/${o.id}`, { method: "PATCH", json: { item_ids: pieces.map((i) => i.id) } });
      const ids = new Set(r.items.map((i) => i.id));
      Object.assign(o, { items: r.items, explanation: r.explanation, edited: true,
                         pack: (o.pack || []).filter((p) => !ids.has(p.id)) });
      onSaved();
      toast("Outfit saved");
      return true;
    } catch (e) {
      toast(e.message, true);
      return false;
    } finally { saveBtn.disabled = false; }
  }

  const { close, requestClose } = openSheet(content, {
    beforeClose: async () => {
      if (!changed()) return true;
      const choice = await askChoice({
        title: "Unsaved changes",
        message: "Do you want to save the changes to this outfit?",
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
  saveBtn.addEventListener("click", async () => { if (await save()) close(); });
  render();
}
