# Dulap – Setup Guide

Step-by-step instructions to get Dulap running on your laptop and then on your phone.
Do the parts in order. Keep a Notepad open to collect the keys as you go.

| Part | What | Time |
|---|---|---|
| 1 | Supabase (database + photo storage) | 5 min |
| 2 | Groq (the AI) | 2 min |
| 3 | Fill in the `.env` file | 2 min |
| 4 | Try it on your laptop | 10 min |
| 5 | Render: put the app online (from GitHub) | 15 min (incl. build) |
| 6 | Install on your phone | 2 min |

> ⚠️ Never share the **secret** keys (Supabase secret key, Groq key) or put them in code. They go only in `.env` (on your laptop) and in the **Environment** settings on Render.

---

## Part 1 – Supabase (database + photo storage)

1. Go to **https://supabase.com** and click **Start your project**. Sign in with GitHub or email.
2. Click **New project**:
   - **Organization:** if asked, create one with any name and the **Free** plan
   - **Project name:** `dulap`
   - **Database password:** click **Generate a password** and save it (not needed by the app)
   - **Region:** **Central EU (Frankfurt)**
   - Click **Create new project** and wait 1–2 minutes.
3. **Create the tables:**
   - In the left sidebar, click **SQL Editor**.
   - In VS Code, open `supabase/schema.sql`, press **Ctrl+A** then **Ctrl+C**.
   - Paste it into the Supabase editor and click **Run** (bottom right).
   - You should see **"Success. No rows returned"**.
   - Check: **Table Editor** shows `items` and `outfits`, and **Storage** shows a bucket called `wardrobe`.
4. **Copy the project URL:**
   - Go to **Project Settings** (gear icon, bottom of the sidebar), then **Data API**.
   - Copy the **Project URL**. It must look like `https://xxxxxxxx.supabase.co`, **without** `/rest/v1/` at the end.
   - Save it as `SUPABASE_URL`.
5. **Copy the SECRET key (not the publishable one):**
   - Go to **Project Settings**, then **API Keys**.
   - In the **Secret keys** section, click the eye / **Reveal** icon and copy the key starting with **`sb_secret_...`**. If there is none, click **+ New secret key**, name it `dulap`, and copy it.
   - Alternative: the **Legacy API keys** tab has a **service_role** key (`eyJ...`), which also works.
   - Save it as `SUPABASE_KEY`.

   > ❌ The **`sb_publishable_...`** key does **not** work for this app. It is the public, browser-side key, and the database is locked so that this key can't read or write your wardrobe (row-level security is on, with no public policies). The app's server needs the **secret** key.

---

## Part 2 – Groq (the AI)

1. Go to **https://console.groq.com** and log in with Google or email.
2. In the left menu, click **API Keys**, then **Create API Key**.
3. Name it `dulap` and click **Submit**.
4. Copy the key (starts with **`gsk_`**). It is shown **only once**. Save it as `LLM_API_KEY`.

---

## Part 3 – Fill in the `.env` file

The `.env` file is in the project folder (`C:\Users\bc2826\Desktop\dulap-web\.env`). Open it in VS Code. It already contains the Supabase URL and a generated `SECRET_KEY`.

Change these lines:

```
APP_PASSWORD=a-password-you-will-type-on-your-phone
SUPABASE_KEY=sb_secret_...
LLM_API_KEY=gsk_...
```

Leave everything else as it is, and save with **Ctrl+S**.

> If you ever need a new `SECRET_KEY`, run this in the terminal and paste the result:
> `.venv\Scripts\python -c "import secrets; print(secrets.token_urlsafe(32))"`

`.env` is excluded from git, so it never gets uploaded.

---

## Part 4 – Try it on your laptop

1. Open the VS Code terminal with **Ctrl+`** and run:
   ```powershell
   cd C:\Users\bc2826\Desktop\dulap-web
   .venv\Scripts\uvicorn app.main:app --reload
   ```
   Wait for `Application startup complete`.
2. Open **http://localhost:8000** in your browser and log in with your `APP_PASSWORD`.
3. **Add clothes:** click **Add**, then **From gallery**, and choose 3–4 photos. You need at least a **top**, a **bottom** (pants/skirt) and **shoes**.
   - The **first** photo takes up to a minute, because it downloads the background-removal model (~43 MB) once. After that, each photo takes a few seconds.
   - Check the AI's tags, fix anything wrong, and click **Save to wardrobe**.
4. **Get outfits:** go to **Today**, type your city, and click **Go**. Tap a few activities (e.g. **+ Office**), then click **✨ Suggest outfits**.
5. To stop the server, press **Ctrl+C** in the terminal.

If something fails, copy the red error text from the terminal.

---

## Part 5 – Render: put the app online

Render runs the app for free and redeploys it automatically every time code is pushed to GitHub
(**https://github.com/brindusacazacu/wardrobe-ai**). The settings are already in the file `render.yaml`.

1. Go to **https://render.com** → **Get Started** → sign up **with GitHub** (easiest: it connects your repos).
2. In the Render dashboard click **New +** → **Blueprint**.
3. Under **Connect a repository**, pick **brindusacazacu/wardrobe-ai** (if it isn't listed, click **Configure account** / **Connect GitHub** and give Render access to that repo) → **Connect**.
4. **Blueprint Name:** `dulap`. Render reads `render.yaml` and shows one service: **dulap (web, free)**.
5. It asks for the secret values. Paste them from your `.env`:

   | Key | Value |
   |---|---|
   | `APP_PASSWORD` | your password |
   | `SUPABASE_URL` | `https://xxxxxxxx.supabase.co` |
   | `SUPABASE_KEY` | `sb_secret_...` |
   | `LLM_API_KEY` | `gsk_...` |

   (`SECRET_KEY` is generated by Render automatically – nothing to do.)
6. Click **Apply** / **Deploy Blueprint**.
7. Open the **dulap** service → **Logs**. The first build takes about **5–10 minutes**. When the status shows **Live** (green), the app is online.
8. Your app address is shown at the top of the service page, like **`https://dulap.onrender.com`**. Save it.

> If Render asks for a credit card for the free plan, stop and tell me – there are other options.

---

## Part 6 – Install it on your phone

1. Open your Render address (**`https://dulap.onrender.com`**) on your phone.
2. Log in with your `APP_PASSWORD`.
3. **Install it:**
   - **Android (Chrome):** tap the **⋮** menu, then **Add to Home screen**, then **Install**.
   - **iPhone (Safari):** tap **Share ⬆**, then **Add to Home Screen**, then **Add**.
4. Open it from the new icon. When asked for **Location** and **Camera**, tap **Allow**.
5. Photograph your clothes from **Add → Take photo**. 25–30 pieces is a good start.

---

## Updating the app later

After any code change, run:

```powershell
git add .
git commit -m "describe the change"
git push
```

This sends the code to GitHub. Render notices the push and redeploys the app automatically (watch it in the service's **Events** / **Logs** on Render). Your phone gets the new version the next time you open the app.

---

## Outfit rules: colors and patterns

The AI is told to follow these rules, and the app also checks them itself. If an outfit breaks one, the app sends it back to the AI with the reason and asks for another one.

- **Patterns:** at most **one** patterned piece per outfit (striped, checked, dotted, floral, print). Everything else is solid, so no stripes with polka dots and no checks with flowers. Scarves, bags and shoes don't count.
- **Colors that never go next to each other:** brown with blue (e.g. brown trousers + a blue top), red with pink, red with orange, red with green, orange with pink, orange with purple.
- **How many colors:** neutrals (black, white, cream, beige, grey, navy, camel, brown, denim) plus at most **two** accent colors.
- **Exceptions:**
  - **Jeans** count as a neutral, so a brown sweater with jeans is fine.
  - **Coats and shoes** are left out of the brown + blue rule: a camel coat over navy or brown boots with navy are classics.
  - **Muted shades** (olive, sage, khaki, dusty pink...) don't clash.

Colors are recognised from the words in each piece's **Color** field, in English or Romanian. A color the app doesn't know (e.g. "teal") isn't checked. When you tag clothes with polka dots, pick the **dotted** pattern.

To change the rules: the text the AI reads is rule 7 in `app/prompts.py`. The check in code is in `app/occasion.py`: `_CLASHES` lists the color pairs, `MAX_ACCENTS` sets the number of accent colors, and `_FAMILIES` lists the color words.

---

## Troubleshooting

| Problem | Fix |
|---|---|
| The app takes ~1 minute to open | Free Render apps sleep after 15 minutes without use. The first open wakes it up – just wait. |
| Deploy failed on Render | Open the service → **Logs**, copy the red error and send it. |
| "SUPABASE_URL / SUPABASE_KEY are not set" | A value is missing or misspelled. Render → dulap → **Environment** → fix it → **Save** (it redeploys). |
| Wardrobe errors / "permission denied for table items" | Run the `grant ...` line (last lines of `supabase/schema.sql`) in the Supabase SQL Editor, and make sure you use the `sb_secret_` key. |
| Supabase errors after a week of no use | The free project paused. Open the Supabase dashboard and click **Resume project**. |
| "AI request failed" | The Groq key is wrong, or the model name changed. Check `LLM_API_KEY`. |
| Login doesn't stick on the phone | Make sure you use the `https://dulap.onrender.com` address (https). |

## Where things are

| What | Where |
|---|---|
| Your keys (laptop) | `.env` |
| Your keys (cloud) | Render → dulap service → **Environment** |
| Database tables, photos | Supabase dashboard → Table Editor / Storage |
| Styling rules the AI follows | `app/prompts.py` (`OUTFIT_RULES`) |
| Style rules checked in code (colors, patterns, hoodie + blazer) | `app/occasion.py` (`style_problems`) |
| All settings | `.env.example` (with explanations) |
