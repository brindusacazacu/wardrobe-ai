# Dulap – AI outfit planner

A phone web app (PWA) that suggests what to wear each day, using photos of your own clothes, the weather forecast and your plans for the day.

- **Add**: photograph a garment. The background is removed (U2-Net/silueta) and the AI fills in category, color, warmth, style and whether it's waterproof.
- **Today**: GPS or a city name gives the hourly forecast (Open-Meteo). You list your activities, and the AI suggests 3 outfits from your clean clothes, shown as a collage. Optionally, one can be rendered on a mannequin.
- **Trip**: a destination, start date and 1–14 days give one outfit per day (or a day + an evening outfit), planned in a single AI call to reuse pieces and keep the suitcase small, plus a packing list you can tick off. Days beyond the 16-day forecast use last year's weather for the same dates.
- **Wear this today** counts the wears for each item and moves it to the laundry after *N* wears.

Stack: FastAPI · vanilla JS · Supabase (Postgres + Storage) · Groq Qwen 3.8 (any OpenAI-compatible API) · Render · Hugging Face (try-on).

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

## 3. Deploy to Render (free)

The repo contains a [render.yaml](render.yaml) Blueprint. On https://render.com: **New + → Blueprint**, pick this repo, fill in the secret values (`APP_PASSWORD`, `SUPABASE_URL`, `SUPABASE_KEY`, `LLM_API_KEY`, `HF_TOKEN`) and deploy. Every push to `main` redeploys automatically. Full click-by-click steps: [SETUP.md](SETUP.md), Part 7.

Then open the `https://….onrender.com` address on your phone and use **Add to Home Screen**.

### Things to know
- Free Render services sleep after 15 min without traffic; the first open after that takes ~30–60 s.
- A free Supabase project pauses after ~1 week of inactivity (resume it from the dashboard).
- The free try-on (Hugging Face ZeroGPU) gives a few renders per day; when it's busy the app shows the collage.
- Background removal runs the `silueta` model directly with onnxruntime (~180 MB RAM), so it fits in the 512 MB free plan.

## Configuration

All settings are environment variables. See [.env.example](.env.example).

| Want to… | Change |
|---|---|
| Use Gemini or OpenRouter instead of Groq | `LLM_BASE_URL`, `LLM_API_KEY`, `LLM_VISION_MODEL`, `LLM_TEXT_MODEL` |
| Use a different try-on Space | `TRYON_SPACE`, `TRYON_API_NAME` (check with `gradio_client.Client(space).view_api()`) |
| Tune the styling rules | [app/prompts.py](app/prompts.py) (`OUTFIT_RULES`) |
| Turn off background removal | `REMBG_ENABLED=false` |
| Use a different cut-out model | `REMBG_MODEL` = `silueta` (default), `u2netp` (tiny), `u2net` (needs >512 MB) |

## Project layout
```
app/main.py      routes, login, outfit flow       app/outfits.py  prompt building + validation
app/ai.py        LLM calls (tagging, outfits)     app/weather.py  Open-Meteo
app/db.py        Supabase tables + storage        app/images.py   resize, background removal
app/tryon.py     HF try-on with fallback          app/laundry.py  wear/wash rules
static/          pages, JS, CSS, PWA manifest + service worker
```
