# Instagram Auto Uploader (Google Sheet + Azure OpenAI + GitHub Actions)
## by: Wan Ulfa Nur Zuhra

This repository automates Instagram video posting for multiple accounts — powered by:

- **Google Sheets** as the content queue  
- **Azure OpenAI** for caption and hashtag generation  
- **Instagram Graph API** for publishing  
- **GitHub Actions** as the scheduler and orchestrator  

Each account can automatically post up to **2 videos per day** (AM + PM),  
with captions generated dynamically from your Google Sheet.

---

## 🧭 Overview

### Workflow Summary

1. You (or your team) add video rows to a Google Sheet — each row = 1 post candidate.  
2. Twice a day, GitHub Actions runs this workflow (cron schedule).  
3. For each account:
   - Finds the next `READY` row.
   - Generates caption and hashtags from the title.
   - Uploads the video to Instagram (or mock mode).
   - Writes back the result into the Google Sheet.

---

## 📂 Repository Structure

| File | Purpose |
|------|----------|
| `main.py` | Core script. Reads the sheet, generates captions, uploads to IG, and updates statuses. |
| `instagram_client.py` | Handles real upload to Instagram Graph API. |
| `mock_instagram_client.py` | Simulates Instagram upload when `ENABLE_IG_POSTING=false`. |
| `.github/workflows/upload.yml` | CI/CD scheduler — runs twice per day (AM/PM). |
| `requirements.txt` | Python dependencies. |
| `discover_ig_ids.py` | Helper to discover Page IDs, IG User IDs, and tokens. |
| `README.md` | (This file) Setup, usage, and maintenance guide. |

---

## 🧩 Google Sheet Template

Your Google Sheet acts as a **content queue**.

Create a sheet (tab name default: `posts`) with these **18 headers**:

account_handle title video_url content_tag lang status run_id ig_user_id caption_generated hashtags creation_id ig_media_id permalink scheduler_slot published_at error_message retries idempotency_key


### Manual Fields (you fill these)

| Column | Description |
|--------|--------------|
| `account_handle` | Must match exactly the handle in your `ACCOUNTS_JSON` (e.g. `@tanyawarlok`). |
| `title` | The title or topic of the video. Captions & hashtags are generated from this. |
| `video_url` | Direct public `.mp4` URL (must be streamable). |
| `content_tag` | Optional keyword or category (e.g. `sports`, `comedy`). |
| `lang` | Optional language code (default `id` for Indonesian). |
| `status` | Leave blank or `READY` to queue a post. |

All other columns are updated automatically by the script.

---

## ⚙️ GitHub Secrets & Variables

In your repository → **Settings → Secrets and Variables → Actions**, add the following:

| Key | Description |
|-----|--------------|
| `SPREADSHEET_ID` | ID from your Google Sheet URL (between `/d/` and `/edit`). |
| `GOOGLE_SA_JSON` | JSON credentials from your Google Service Account (must have Editor access to the Sheet). |
| `ACCOUNTS_JSON` | JSON containing Instagram accounts, page tokens, and IG user IDs. |
| `AZURE_OPENAI_ENDPOINT` | Your Azure OpenAI endpoint URL (e.g. `https://your-resource.openai.azure.com`). |
| `AZURE_OPENAI_API_KEY` | API key for Azure OpenAI. |
| `AZURE_OPENAI_DEPLOYMENT` | Model deployment name in Azure OpenAI. |
| (optional) `AZURE_OPENAI_API_VERSION` | Default `2024-06-01`. |
| (optional) `ENABLE_IG_POSTING` | `true` or `false` (mock mode). |
| (optional) `ENABLE_CAPTION_GEN` | `true` to enable Azure OpenAI caption generation. |
| (optional) `SHEET_NAME` | If your tab name isn’t `posts`. |

---

## 🔑 ACCOUNTS_JSON Format

Store this in GitHub Secrets → `ACCOUNTS_JSON`:

```json
{
  "timezone": "Asia/Jakarta",
  "accounts": [
    {
      "handle": "@tanyawarlok",
      "ig_user_id": "17841477658817313",
      "page_access_token": "EAAG...XYZ",
      "language": "id"
    },
    {
      "handle": "@detectiveclay",
      "ig_user_id": "17841477754886147",
      "page_access_token": "EAAG...ABC",
      "language": "id"
    }
  ]
}
```

To add a new account, simply append another object to the accounts array — no code changes required.

## 🧠 Generating ACCOUNTS_JSON Automatically

Use the helper script discover_ig_ids.py
.

It lists all your Pages, Page IDs, IG IDs, and builds a JSON template automatically.
```
pip install requests
FB_LONG_LIVED_USER_TOKEN="EAAG..." python discover_ig_ids.py --pretty --out accounts.json
```

Then copy the JSON output into your GitHub Secret ACCOUNTS_JSON.

## 🕒 Scheduling

The workflow is triggered twice per day (UTC time ≈ 09:00 & 18:00 WIB):
```
on:
  schedule:
    - cron: "0 2 * * *"   # 09:00 WIB
    - cron: "0 11 * * *"  # 18:00 WIB
```

Each run processes 1 post per account (the first READY or blank row).
With two runs per day ⇒ 2 posts per account per day.

You can adjust the schedule in .github/workflows/upload.yml.

## 🧩 Maintenance

| Task                      | Frequency     | Description                                            |
| ------------------------- | ------------- | ------------------------------------------------------ |
| Refresh Instagram tokens  | Every 60 days | Use Graph API to exchange new Long-Lived tokens.       |
| Check Google Sheet access | Once          | Ensure SA still has Editor access.                     |
| Update OpenAI model       | As needed     | Replace `AZURE_OPENAI_DEPLOYMENT` with new model name. |
| Add new account           | Anytime       | Just update `ACCOUNTS_JSON`.                           |


