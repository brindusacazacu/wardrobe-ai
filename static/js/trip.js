import { api, apiWeather, esc, h, nav, registerSW, toast } from "./common.js";
import { outfitCard } from "./outfit-card.js";

nav("trip");
registerSW();

const $ = (id) => document.getElementById(id);
const store = {
  get(k, d) { try { return JSON.parse(localStorage.getItem(k)) ?? d; } catch { return d; } },
  set(k, v) { try { localStorage.setItem(k, JSON.stringify(v)); } catch {} },
};
const iso = (d) => d.toLocaleDateString("sv-SE"); // local YYYY-MM-DD
const today = iso(new Date());

// ---------- form ----------
const form = store.get("tripForm", { city: "", start: today, days: 3, perDay: 1, note: "" });
for (let n = 1; n <= 14; n++) $("days").append(h(`<option value="${n}">${n} ${n === 1 ? "day" : "days"}</option>`));
$("city").value = form.city;
$("start").value = form.start < today ? today : form.start;
$("start").min = today;
$("days").value = form.days;
$("note").value = form.note;
const setPerDay = (n) => {
  form.perDay = n;
  $("perDay").querySelectorAll("[data-n]").forEach((b) => b.classList.toggle("on", Number(b.dataset.n) === n));
};
setPerDay(form.perDay);
$("perDay").querySelectorAll("[data-n]").forEach((b) => b.addEventListener("click", () => setPerDay(Number(b.dataset.n))));

function readForm() {
  Object.assign(form, {
    city: $("city").value.trim(), start: $("start").value, days: Number($("days").value), note: $("note").value.trim(),
  });
  store.set("tripForm", form);
  return form;
}

// ---------- plan ----------
let trip = store.get("trip", null); // last plan: API answer + packed: {itemId: true}

async function generate() {
  const f = readForm();
  if (!f.city) return toast("Type where you're going", true);
  if (!f.start || f.start < today) return toast("Pick a start date from today on", true);
  const btns = [$("gen"), $("regen")];
  btns.forEach((b) => (b.disabled = true));
  $("gen").innerHTML = `<div class="spinner"></div> Planning ${f.days} ${f.days === 1 ? "day" : "days"}…`;
  try {
    const res = await apiWeather("/api/trips/generate",
      { city: f.city, start: f.start, days: f.days, per_day: f.perDay, note: f.note });
    trip = { ...res, packed: {} };
    save();
    render();
    $("results").scrollIntoView({ behavior: "smooth" });
  } catch (e) {
    toast(e.message, true);
  } finally {
    btns.forEach((b) => (b.disabled = false));
    $("gen").innerHTML = "🧳 Plan my outfits";
  }
}

function save() { store.set("trip", trip); }

const dayName = (date) => new Date(date + "T12:00").toLocaleDateString("en-GB", { weekday: "short", day: "numeric", month: "short" });

function weatherLine(d) {
  const s = d.summary || {};
  if (s.temp_min == null) return "weather unknown";
  const rain = s.rain_hours?.length ? (s.precip_prob_max ? ` · rain ${s.precip_prob_max}%` : " · rain likely") : "";
  return `${Math.round(s.temp_min)}° / ${Math.round(s.temp_max)}° · ${s.conditions || ""}${rain}`
    + (d.estimate ? " · based on last year" : "");
}

function render() {
  if (!trip) return;
  $("results").classList.remove("hidden");
  const n = trip.days.length;
  $("tripTitle").textContent = `${trip.label} · ${n} ${n === 1 ? "day" : "days"}`;

  // packing list
  const box = $("packlist");
  box.innerHTML = "";
  const updateCount = () => {
    const done = trip.packing.filter((i) => trip.packed[i.id]).length;
    $("packCount").textContent = `${done}/${trip.packing.length} packed`;
  };
  trip.packing.forEach((it) => {
    const label = [it.color, it.subcategory || it.category].filter(Boolean).join(" ");
    const tile = h(`<button type="button" class="${trip.packed[it.id] ? "packed" : ""}" aria-pressed="${!!trip.packed[it.id]}">
      <img src="${esc(it.cutout_url)}" alt="" loading="lazy"><span>${esc(label)}</span></button>`);
    tile.addEventListener("click", () => {
      trip.packed[it.id] = !trip.packed[it.id];
      tile.classList.toggle("packed", trip.packed[it.id]);
      tile.setAttribute("aria-pressed", trip.packed[it.id]);
      save();
      updateCount();
    });
    box.append(tile);
  });
  updateCount();
  $("warnings").innerHTML = (trip.warnings || []).map((w) => `<li>🧺 ${esc(w)}</li>`).join("");

  // days
  const list = $("dayList");
  list.innerHTML = "";
  trip.days.forEach((d) => {
    const sec = h(`<section class="trip-day">
      <h2>Day ${d.day} · ${esc(dayName(d.date))}</h2>
      <p class="muted small">${esc(weatherLine(d))}</p>
      <div class="${d.outfits.length > 1 ? "carousel" : ""}"></div></section>`);
    const holder = sec.querySelector("div");
    if (!d.outfits.length) holder.append(h(`<p class="card muted">No outfit for this day. Tap “Again” to re-plan.</p>`));
    d.outfits.forEach((o) => holder.append(outfitCard(o, {
      onChange: save,
      kicker: d.outfits.length > 1 ? (o.evening ? "Evening" : "Day") : "",
      canWear: d.date <= today,
      wearLabel: d.date <= today ? "👕 Wear this today" : "👕 Wear (on the day)",
    })));
    list.append(sec);
  });
}

$("tripForm").addEventListener("submit", (e) => { e.preventDefault(); generate(); });
$("regen").addEventListener("click", generate);
render();
