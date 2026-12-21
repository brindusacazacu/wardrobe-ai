// Outfit card (collage, pack, "wear") shared by the Today and Trip pages.
import { api, esc, h, toast } from "./common.js";

export function collage(items) {
  const main = items.filter((i) => ["top", "dress", "bottom", "shoes"].includes(i.category));
  const side = items.filter((i) => ["outerwear", "legwear", "accessory"].includes(i.category));
  const img = (i) => `<img src="${esc(i.cutout_url)}" class="${i.category}" alt="${esc(i.subcategory || i.category)}" loading="lazy">`;
  return `<div class="collage"><div class="main">${main.map(img).join("")}</div><div class="side">${side.map(img).join("")}</div></div>`;
}

/**
 * o: outfit from the API. Options:
 * - onChange(): called after o.worn changes (save it)
 * - kicker: small label above the name (e.g. "Evening")
 * - wearLabel: text of the wear button; canWear: false disables it (e.g. a future trip day)
 * - pick: for a day ahead, the button picks the outfit for that day instead of wearing it:
 *   { picked, label, pickedLabel, onToggle() } (onToggle returns whether it is picked now)
 */
export function outfitCard(o, { onChange = () => {}, kicker = "", wearLabel = "👕 Wear this today", canWear = true,
                               pick = null } = {}) {
  const card = h(`<article class="card outfit">
      ${kicker ? `<span class="kicker">${esc(kicker)}</span>` : ""}
      <h3>${esc(o.name)}</h3>
      <div class="visual">${collage(o.items)}</div>
      <p>${esc(o.explanation)}</p>
      ${o.pack?.length ? `<div class="pack"><span class="small muted">🎒 Pack</span>${o.pack.map((i) =>
        `<img src="${esc(i.cutout_url)}" alt="${esc(i.subcategory || i.category)}" title="${esc(i.subcategory || i.category)}">`).join("")}</div>` : ""}
      <div class="actions">
        <button class="btn primary" data-act="wear">${o.worn ? "✓ Wearing it" : esc(wearLabel)}</button>
      </div></article>`);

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
      wear.textContent = "✓ Wearing it";
      toast(r.now_in_laundry?.length ? `Enjoy! To the laundry after today: ${r.now_in_laundry.join(", ")}` : "Enjoy your day!");
    } catch (e) { wear.disabled = false; toast(e.message, true); }
  });
  return card;
}
