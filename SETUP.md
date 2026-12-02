# Dulap – Setup Guide

Step-by-step instructions to get Dulap running on your laptop and then on your phone.
Do the parts in order. Keep a Notepad open to collect the keys as you go.

| Part | What | Time |
|---|---|---|
| 1 | Supabase (database + photo storage) | 5 min |
| 2 | Groq (the AI) | 2 min |
| 3 | Fill in the `.env` file | 2 min |
| 4 | Try it on your laptop | 10 min |
| 5 | Mannequin photo (optional) | 5 min |
| 6 | Hugging Face account + tokens | 5 min |
| 7 | Create the Space (cloud hosting) | 5 min |
| 8 | Upload the code | 15 min (incl. build) |
| 9 | Install on your phone | 2 min |

> ⚠️ Never share the **secret** keys (Supabase secret key, Groq key, Hugging Face tokens) or put them in code. They go only in `.env` (on your laptop) and in the Space **Secrets** (on Hugging Face).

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
   - The **first** photo takes 1–2 minutes, because it downloads the background-removal model (~170 MB) once. After that, each photo takes a few seconds.
   - Check the AI's tags, fix anything wrong, and click **Save to wardrobe**.
4. **Get outfits:** go to **Today**, type your city, and click **Go**. Tap a few activities (e.g. **+ Office**), then click **✨ Suggest outfits**.
5. To stop the server, press **Ctrl+C** in the terminal.

If something fails, copy the red error text from the terminal.

---

## Part 5 – Mannequin photo (optional, for "See on mannequin")

1. Search **pexels.com** or **unsplash.com** (free images) for *"dress form mannequin white background"*.
2. Choose an image that is **front-facing**, **full body**, on a **plain background**, in **portrait** orientation.
3. Create a folder `img` inside `static`, and save the image as:
   `C:\Users\bc2826\Desktop\dulap-web\static\img\mannequin.png`

Without this file, the app shows the clothing collage only, and everything else works. The try-on models are trained on photos of people, so results on a dress form can look odd. A neutral full-body photo of a person may work better.

---

## Part 6 – Hugging Face account + tokens

1. Go to **https://huggingface.co**, click **Sign Up**, and **confirm your email**. The confirmation is required.
2. Click your avatar (top right), then **Settings**, then **Access Tokens**, then **Create new token**:
   - **Token type:** **Read**, name `dulap-tryon`. Click **Create token**.
   - Copy the `hf_...` value and save it as `HF_TOKEN`. Also add `HF_TOKEN=hf_...` to your `.env`.
3. Create a second token:
   - **Token type:** **Write**, name `dulap-deploy`.
   - Save it as the **deploy token**. It is the password you'll use in Part 8.

---

## Part 7 – Create the Space (where the app will run)

1. Go to **https://huggingface.co/new-space**.
2. Fill in:
   - **Space name:** `dulap`
   - **Select the Space SDK:** **Docker**, then template **Blank**
   - **Space hardware:** **CPU basic · Free**
   - **Visibility:** **Public**. This is needed so your phone can open it; your app password protects your data.
3. Click **Create Space**.
4. **Add the secrets:** open the Space's **Settings** tab and scroll to **Variables and secrets**. Click **New secret** once for each row:

   | Name | Value (same as in `.env`) |
   |---|---|
   | `APP_PASSWORD` | your password |
   | `SECRET_KEY` | the random string |
   | `SUPABASE_URL` | `https://xxxxxxxx.supabase.co` |
   | `SUPABASE_KEY` | `sb_secret_...` |
   | `LLM_API_KEY` | `gsk_...` |
   | `HF_TOKEN` | `hf_...` (Read token) |

---

## Part 8 – Upload the code to the Space

In the VS Code terminal (stop the local server first with **Ctrl+C**), run these commands **one at a time**. Replace **`YOURUSER`** with your Hugging Face username.

```powershell
cd C:\Users\bc2826\Desktop\dulap-web
git init -b main
git lfs install
git lfs track "*.png" "*.jpg"
git add .
git commit -m "Dulap first version"
git remote add space https://huggingface.co/spaces/YOURUSER/dulap
git push --force space main
```

- **Why `git lfs`:** Hugging Face rejects images (icons, mannequin) unless they are stored with Git LFS.
- **Why `--force`:** the new Space already contains a default README, and this replaces it. That's safe, because the Space is empty.
- **When asked to log in** (it may be a pop-up window): the username is your HF username, and the password is the **Write** token, not your account password.
- **If git says "Please tell me who you are",** run these, then repeat the `git commit` line:
  ```powershell
  git config --global user.name "Your Name"
  git config --global user.email "your-email"
  ```

**Then wait for the build:**
- Go back to the Space page. It shows **Building**.
- Click **Logs** to watch. The first build takes about **5–10 minutes**.
- When it shows **Running**, the app is live.

---

## Part 9 – Install it on your phone

1. Open **`https://YOURUSER-dulap.hf.space`** on your phone. Use this direct address, not the `huggingface.co/spaces/...` page.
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
git push space main
```

The Space rebuilds by itself, and your phone gets the new version on the next open.

---

## Troubleshooting

| Problem | Fix |
|---|---|
| The app takes ~1 minute to open | The Space was asleep after 2 days without use. Just wait. |
| "SUPABASE_URL / SUPABASE_KEY are not set" | A secret is missing or misspelled in the Space settings. Fix it, then go to **Settings → Factory reboot**. |
| Wardrobe errors / "permission denied for table items" | Run the `grant ...` line (last lines of `supabase/schema.sql`) in the Supabase SQL Editor, and make sure you use the `sb_secret_` key. |
| Supabase errors after a week of no use | The free project paused. Open the Supabase dashboard and click **Resume project**. |
| "AI request failed" | The Groq key is wrong, or the model name changed. Check `LLM_API_KEY`. |
| "See on mannequin" says busy or out of quota | That's normal on the free tier (about 3–5 per day). The collage still works. |
| Login doesn't stick on the phone | Make sure you use the `https://YOURUSER-dulap.hf.space` address. |

## Where things are

| What | Where |
|---|---|
| Your keys (laptop) | `.env` |
| Your keys (cloud) | Hugging Face Space → Settings → Variables and secrets |
| Database tables, photos | Supabase dashboard → Table Editor / Storage |
| Styling rules the AI follows | `app/prompts.py` (`OUTFIT_RULES`) |
| All settings | `.env.example` (with explanations) |
