---
title: Dulap
emoji: 👗
colorFrom: yellow
colorTo: red
sdk: docker
app_port: 7860
pinned: false
---

# Dulap – AI outfit planner

A phone web app (PWA) that suggests what to wear each day, using photos of your own clothes, the weather forecast and your plans for the day.

- **Add**: photograph a garment. The background is removed (rembg) and the AI fills in category, color, warmth, style and whether it's waterproof.
- **Today**: GPS or a city name gives the hourly forecast (Open-Meteo). You list your activities, and the AI suggests 3 outfits from your clean clothes, shown as a collage. Optionally, one can be rendered on a mannequin.
- **Wear this today** counts the wears for each item and moves it to the laundry after *N* wears.

Stack: FastAPI · vanilla JS · Supabase (Postgres + Storage) · Groq Qwen 3.8 (any OpenAI-compatible API) · Hugging Face Spaces.

👉 **Detailed step-by-step setup: [SETUP.md](SETUP.md)**

---

## 1. Create the accounts (about 15 min, all free, no card)

**Supabase** ([supabase.com](https://supabase.com))
1. Create a new project (pick an EU region).
2. Go to **SQL Editor**, then **New query**, paste [supabase/schema.sql](supabase/schema.sql) and click **Run**. This creates the tables and the private `wardrobe` bucket.
3. Under **Project Settings → API**, copy the **Project URL** into `SUPABASE_URL` and the **service_role** key into `SUPABASE_KEY`.

**Groq** ([console.groq.com/keys](https://console.groq.com/keys)): create an API key and put it in `LLM_API_KEY`.

**Hugging Face** ([huggingface.co](https://huggingface.co))
- Under **Settings → Access Tokens**, create one *Read* token for `HF_TOKEN` (used by the try-on) and one *Write* token (used to deploy).

**Mannequin photo** (needed only for "See on mannequin"): save a front-facing, full-body photo of a dress-form mannequin or a neutral model on a plain background as `static/img/mannequin.png`, roughly 768×1024. Without it, the app shows the collage only.

## 2. Run locally

```powershell
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt -r requirements-dev.txt
copy .env.example .env      # then fill in the values
python scripts/make_icons.py
uvicorn app.main:app --reload
```
Open http://localhost:8000. To try it from your phone on the same Wi-Fi, run `uvicorn app.main:app --host 0.0.0.0` and open `http://<laptop-ip>:8000`. GPS and PWA install only work over HTTPS, so test those after deploying.

Tests: `pytest`

## 3. Deploy to Hugging Face Spaces

1. On huggingface.co, go to **New Space**, choose SDK **Docker** (blank template) and visibility **Public**. (Phones can't open private Spaces without logging in to HF. The app password protects your data.)
2. In the Space, under **Settings → Variables and secrets**, add every value from `.env` as a **Secret**: `APP_PASSWORD`, `SECRET_KEY`, `SUPABASE_URL`, `SUPABASE_KEY`, `LLM_API_KEY`, `HF_TOKEN`, …
3. Push the code:
   ```powershell
   git init
   git add .
   git commit -m "Dulap"
   git remote add space https://huggingface.co/spaces/<your-user>/<space-name>
   git push space main      # user: your HF username, password: the *Write* token
   ```
   The first build takes about 5–10 min (it downloads the rembg model).
4. On your phone, open **`https://<your-user>-<space-name>.hf.space`**. Use this direct URL, not the huggingface.co/spaces page. Then:
   - **Android (Chrome)**: menu ⋮, then **Add to Home screen / Install app**
   - **iPhone (Safari)**: Share, then **Add to Home Screen**

### Things to know
- A public Space shows the **source code**. Your secrets, photos and data are never part of it; they live in Space secrets and Supabase.
- A free Space goes to sleep after about 48 h without visits. The next first load takes about 30–60 s.
- A free Supabase project pauses after about 1 week of no activity. Resume it from the dashboard.
- The free try-on (HF ZeroGPU) gives about 3–5 renders per day and is sometimes busy, so the app falls back to the collage.

## Configuration

All settings are environment variables. See [.env.example](.env.example).

| Want to… | Change |
|---|---|
| Use Gemini or OpenRouter instead of Groq | `LLM_BASE_URL`, `LLM_API_KEY`, `LLM_VISION_MODEL`, `LLM_TEXT_MODEL` |
| Use a different try-on Space | `TRYON_SPACE`, `TRYON_API_NAME` (check with `gradio_client.Client(space).view_api()`) |
| Tune the styling rules | [app/prompts.py](app/prompts.py) (`OUTFIT_RULES`) |
| Run on a small server without rembg | `REMBG_ENABLED=false` |

## Project layout
```
app/main.py      routes, login, outfit flow       app/outfits.py  prompt building + validation
app/ai.py        LLM calls (tagging, outfits)     app/weather.py  Open-Meteo
app/db.py        Supabase tables + storage        app/images.py   resize, rembg, composites
app/tryon.py     HF try-on with fallback          app/laundry.py  wear/wash rules
static/          pages, JS, CSS, PWA manifest + service worker
```
