// Outfit card (collage, pack, "see on mannequin", "wear") shared by the Today and Trip pages.
import { api, esc, h, toast } from "./common.js";

export function collage(items) {
  const main = items.filter((i) => ["top", "dress", "bottom", "shoes"].includes(i.category));
  const side = items.filter((i) => ["outerwear", "legwear", "accessory"].includes(i.category));
  const img = (i) => `<img src="${esc(i.cutout_url)}" class="${i.category}" alt="${esc(i.subcategory || i.category)}" loading="lazy">`;
  return `<div class="collage"><div class="main">${main.map(img).join("")}</div><div class="side">${side.map(img).join("")}</div></div>`;
}

/**
 * o: outfit from the API. Options:
 * - onChange(): called after o.worn / o.tryon_url change (save it)
 * - kicker: small label above the name (e.g. "Evening")
 * - wearLabel: text of the wear button; canWear: false disables it (e.g. a future trip day)
 */
export function outfitCard(o, { onChange = () => {}, kicker = "", wearLabel = "👕 Wear this today", canWear = true } = {}) {
  const card = h(`<article class="card outfit">
      ${kicker ? `<span class="kicker">${esc(kicker)}</span>` : ""}
      <h3>${esc(o.name)}</h3>
      <div class="visual">${collage(o.items)}</div>
      <p>${esc(o.explanation)}</p>
      ${o.pack?.length ? `<div class="pack"><span class="small muted">🎒 Pack</span>${o.pack.map((i) =>
        `<img src="${esc(i.cutout_url)}" alt="${esc(i.subcategory || i.category)}" title="${esc(i.subcategory || i.category)}">`).join("")}</div>` : ""}
      <div class="actions">
        <button class="btn ghost" data-act="tryon">🧍 See on mannequin</button>
        <button class="btn primary" data-act="wear">${o.worn ? "✓ Wearing it" : esc(wearLabel)}</button>
      </div></article>`);

  const wear = card.querySelector("[data-act=wear]");
  if (o.worn || !canWear) wear.disabled = true;
  wear.addEventListener("click", async () => {
    wear.disabled = true;
    try {
      const r = await api(`/api/outfits/${o.id}/wear`, { method: "POST" });
      o.worn = true;
      onChange();
      wear.textContent = "✓ Wearing it";
      toast(r.now_in_laundry?.length ? `Enjoy! To the laundry after today: ${r.now_in_laundry.join(", ")}` : "Enjoy your day!");
    } catch (e) { wear.disabled = false; toast(e.message, true); }
  });

  const tryBtn = card.querySelector("[data-act=tryon]");
  const visual = card.querySelector(".visual");
  let showingTryon = false;
  tryBtn.addEventListener("click", async () => {
    if (o.tryon_url) {
      showingTryon = !showingTryon;
      visual.innerHTML = showingTryon ? `<img class="tryon-img" src="${esc(o.tryon_url)}" alt="Outfit on mannequin">` : collage(o.items);
      tryBtn.textContent = showingTryon ? "🧩 Show pieces" : "🧍 See on mannequin";
      return;
    }
    tryBtn.disabled = true;
    tryBtn.innerHTML = `<div class="spinner"></div> Rendering (≤2 min)`;
    try {
      const r = await api(`/api/outfits/${o.id}/tryon`, { method: "POST" });
      if (r.url && r.message) { // partial render: show it, but allow another try later
        visual.innerHTML = `<img class="tryon-img" src="${esc(r.url)}" alt="Outfit partly on mannequin">`;
        toast(r.message, true);
        tryBtn.textContent = "🧍 Try again";
      } else if (r.url) {
        o.tryon_url = r.url;
        onChange();
        showingTryon = true;
        visual.innerHTML = `<img class="tryon-img" src="${esc(r.url)}" alt="Outfit on mannequin">`;
        tryBtn.textContent = "🧩 Show pieces";
      } else {
        toast(r.message || "Mannequin preview unavailable right now", true);
        tryBtn.textContent = "🧍 See on mannequin";
      }
    } catch (e) {
      toast(e.message, true);
      tryBtn.textContent = "🧍 See on mannequin";
    } finally { tryBtn.disabled = false; }
  });
  return card;
}
