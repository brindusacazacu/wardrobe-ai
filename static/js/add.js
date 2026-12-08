import { api, esc, h, itemForm, nav, registerSW, shrinkImage, toast } from "./common.js";

nav("add");
registerSW();

const queue = document.getElementById("queue");
const SAVED_FADE_MS = 4000; // "✓ Saved" cards clear themselves after this long
let chain = Promise.resolve(); // analyze photos one at a time (gentle on free API limits)

function onFiles(e) {
  const files = [...e.target.files];
  e.target.value = "";
  files.forEach((f) => {
    // camera photos are several MB each: the preview is let go as soon as the analysis is done
    const preview = URL.createObjectURL(f);
    const card = h(`<div class="card"><div class="pending">
      <img src="${preview}" alt=""><div class="spinner"></div>
      <span class="muted">Waiting…</span></div></div>`);
    queue.prepend(card);
    chain = chain.then(() => analyze(f, card)).finally(() => URL.revokeObjectURL(preview));
  });
}

const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

// A photo just taken with the camera is sometimes still being written when the browser hands it
// over: reading or uploading it right away fails. Copy it into memory, retrying for a few seconds.
async function readPhoto(file) {
  for (let i = 0; ; i++) {
    try {
      const buf = await file.arrayBuffer();
      if (buf.byteLength > 0) return new Blob([buf], { type: file.type || "image/jpeg" });
    } catch (e) { if (i >= 5) throw e; }
    if (i >= 5) return file;
    await sleep(600 * (i + 1));
  }
}

// Network hiccups and a server that is waking up are retried automatically before asking the user.
const transient = (e) => /connection|restarting|waking|busy/i.test(e.message || "");

async function upload(blob) {
  for (let i = 0; ; i++) {
    const fd = new FormData();
    fd.append("file", blob, "photo.jpg");
    try {
      return await api("/api/items/analyze", { method: "POST", body: fd });
    } catch (e) {
      if (i >= 3 || !transient(e)) throw e;
      await sleep(3000 * (i + 1));
    }
  }
}

async function analyze(file, card) {
  card.querySelector(".muted").textContent = "Removing background & tagging…";
  try {
    const blob = await shrinkImage(await readPhoto(file));
    review(await upload(blob), card);
  } catch (e) {
    card.innerHTML = "";
    card.append(h(`<div class="row"><span class="grow">⚠️ ${esc(e.message)}</span></div>`));
    const retry = h(`<button class="btn ghost">Retry</button>`);
    retry.addEventListener("click", () => { card.innerHTML = `<div class="pending"><div class="spinner"></div><span class="muted"></span></div>`; analyze(file, card); });
    card.firstElementChild.append(retry);
  }
}

function review(res, card) {
  const form = itemForm(res.tags);
  card.innerHTML = "";
  const body = h(`<div class="stack">
    <img class="sheet-img" src="${esc(res.cutout_url)}" alt="">
    ${res.warning ? `<p class="small" style="color:var(--danger)">${esc(res.warning)}</p>` : `<p class="muted small" style="margin:0">Check the AI's guess and fix anything that's off.</p>`}
    <div class="form"></div>
    <div class="row"><button class="btn ghost" data-a="skip">Discard</button><button class="btn primary grow" data-a="save">Save to wardrobe</button></div>
  </div>`);
  body.querySelector(".form").append(form.el);
  card.append(body);

  body.querySelector("[data-a=skip]").addEventListener("click", () => {
    card.remove();
    // the photos were already uploaded during analysis: delete them too
    api("/api/items/discard", { json: { image_path: res.image_path, cutout_path: res.cutout_path } }).catch(() => {});
  });
  body.querySelector("[data-a=save]").addEventListener("click", async (e) => {
    e.target.disabled = true;
    try {
      const item = await api("/api/items", { json: { ...form.values(), image_path: res.image_path, cutout_path: res.cutout_path } });
      card.innerHTML = "";
      card.append(h(`<div class="pending"><img src="${esc(item.cutout_url)}" alt=""><span>✓ Saved: ${esc([item.color, item.subcategory || item.category].filter(Boolean).join(" "))}</span></div>`));
      setTimeout(() => {
        card.classList.add("fade-out");
        setTimeout(() => card.remove(), 400);
      }, SAVED_FADE_MS);
    } catch (err) { e.target.disabled = false; toast(err.message, true); }
  });
}

document.getElementById("camera").addEventListener("change", onFiles);
document.getElementById("gallery").addEventListener("change", onFiles);
