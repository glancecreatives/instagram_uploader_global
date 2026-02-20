#!/usr/bin/env python3
# -*- coding: utf-8 -*-

import os, sys, json, re, hashlib, logging, base64, time
from datetime import datetime
from typing import Dict, Any, List, Optional

import requests
from dateutil import tz
from google.oauth2 import service_account
from googleapiclient.discovery import build

# ========= Logging =========
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
log = logging.getLogger("ig-uploader")

# ========= Feature Flags =========
ENABLE_IG_POSTING = os.getenv("ENABLE_IG_POSTING", "false").lower() == "true"
ENABLE_CAPTION_GEN = os.getenv("ENABLE_CAPTION_GEN", "true").lower() == "true"

# ========= ENV =========
SPREADSHEET_ID = os.environ.get("SPREADSHEET_ID", "").strip()
SHEET_NAME = os.getenv("SHEET_NAME", "posts").strip()

if not SPREADSHEET_ID:
    print("ENV SPREADSHEET_ID kosong. Set GitHub Secret 'SPREADSHEET_ID'.", file=sys.stderr)
    sys.exit(2)

def load_json_env(name: str, allow_b64: bool = True) -> dict:
    raw = os.getenv(name, "").strip()
    if raw:
        if raw[:1] in "{[":
            try:
                return json.loads(raw)
            except json.JSONDecodeError as e:
                print(f"{name} bukan JSON valid: {e}", file=sys.stderr); sys.exit(2)
        if allow_b64:
            try:
                decoded = base64.b64decode(raw).decode("utf-8")
                return json.loads(decoded)
            except Exception:
                pass
        print(f"{name} tidak berisi JSON atau base64 JSON yang valid.", file=sys.stderr); sys.exit(2)
    raw_b64 = os.getenv(name + "_B64", "").strip()
    if raw_b64:
        try:
            decoded = base64.b64decode(raw_b64).decode("utf-8")
            return json.loads(decoded)
        except Exception as e:
            print(f"{name}_B64 tidak valid: {e}", file=sys.stderr); sys.exit(2)
    print(f"ENV {name} kosong. Pastikan Secret '{name}' diisi.", file=sys.stderr); sys.exit(2)

ACCOUNTS_JSON = load_json_env("ACCOUNTS_JSON")
GOOGLE_SA_JSON = load_json_env("GOOGLE_SA_JSON")

# ========= Config & Accounts =========
def extract_accounts(cfg: dict) -> List[dict]:
    if "accounts" in cfg and isinstance(cfg["accounts"], list):
        return cfg["accounts"]
    for alt in ("account", "ig_accounts", "profiles"):
        if alt in cfg:
            val = cfg[alt]
            if isinstance(val, dict): return [val]
            if isinstance(val, list): return val
    raise SystemExit("ACCOUNTS_JSON harus punya array 'accounts'.")

accounts_list = extract_accounts(ACCOUNTS_JSON)
if not accounts_list:
    raise SystemExit("ACCOUNTS_JSON tidak berisi akun.")

TZ_WIB = tz.gettz(ACCOUNTS_JSON.get("timezone", "Asia/Jakarta"))
ACCOUNT_MAP = {a["handle"]: a for a in accounts_list if "handle" in a}

# Azure OpenAI (opsional)
AZURE_OPENAI_ENDPOINT = os.getenv("AZURE_OPENAI_ENDPOINT", "")
AZURE_OPENAI_API_KEY = os.getenv("AZURE_OPENAI_API_KEY", "")
AZURE_OPENAI_DEPLOYMENT = os.getenv("AZURE_OPENAI_DEPLOYMENT", "")
AZURE_OPENAI_API_VERSION = os.getenv("AZURE_OPENAI_API_VERSION", "2024-06-01")
try:
    from openai import AzureOpenAI
    _aoai_available = True
except Exception:
    _aoai_available = False

# ========= Google Sheets =========
SCOPES = ["https://www.googleapis.com/auth/spreadsheets"]

def sheets_service():
    creds = service_account.Credentials.from_service_account_info(GOOGLE_SA_JSON, scopes=SCOPES)
    return build("sheets", "v4", credentials=creds)

def a1(cols: str) -> str:
    return f"'{SHEET_NAME}'!{cols}"

# ======== Header & Index Mapping (18 kolom: A..R) ========
HEADER = [
    "account_handle",   # A  (0)
    "title",            # B  (1)
    "video_url",        # C  (2)
    "content_tag",      # D  (3)
    "lang",             # E  (4)
    "status",           # F  (5)
    "run_id",           # G  (6)
    "ig_user_id",       # H  (7)
    "caption_generated",# I  (8)
    "hashtags",         # J  (9)
    "creation_id",      # K  (10)
    "ig_media_id",      # L  (11)
    "permalink",        # M  (12)
    "scheduler_slot",   # N  (13)
    "published_at",     # O  (14)
    "error_message",    # P  (15)
    "retries",          # Q  (16)
    "idempotency_key"   # R  (17)
]
IDX = {k:i for i,k in enumerate(HEADER)}

def read_all_rows() -> List[List[str]]:
    svc = sheets_service().spreadsheets().values()
    res = svc.get(spreadsheetId=SPREADSHEET_ID, range=a1("A1:R")).execute()
    return res.get("values", [])

def update_row(row_idx_1based: int, values: List[Any]):
    while len(values) < len(HEADER):
        values.append("")
    svc = sheets_service().spreadsheets().values()
    body = {"values": [values[:len(HEADER)]]}
    svc.update(
        spreadsheetId=SPREADSHEET_ID,
        range=a1(f"A{row_idx_1based}:R{row_idx_1based}"),
        valueInputOption="RAW",
        body=body
    ).execute()

# ========= Helpers =========
def normalize_row(row: List[str]) -> List[str]:
    return (row + [""] * len(HEADER))[:len(HEADER)]

def now_utc_iso():
    return datetime.utcnow().replace(microsecond=0).isoformat() + "Z"

def current_slot_wib() -> str:
    wib_now = datetime.now(TZ_WIB)
    return "AM" if wib_now.hour < 12 else "PM"

def idempotency_key(handle: str, video_url: str, slot: str):
    return hashlib.sha256(f"{handle}|{video_url}|{slot}".encode()).hexdigest()[:16]

def is_video_url_ok(url: str) -> bool:
    try:
        h = requests.head(url, timeout=30, allow_redirects=True)
        ctype = (h.headers.get("Content-Type") or "").lower()
        return h.ok and ("video/" in ctype or url.lower().endswith(".mp4"))
    except Exception:
        return False

def unwrap_retry_error(e: Exception) -> str:
    """
    If Tenacity RetryError wraps the real IGError, unwrap to show the underlying message.
    """
    try:
        from tenacity import RetryError
        if isinstance(e, RetryError) and getattr(e, "last_attempt", None):
            inner = e.last_attempt.exception()
            return f"{type(inner).__name__}: {inner}"
    except Exception:
        pass
    return f"{type(e).__name__}: {e}"

# ========= Instagram Clients (real/mock) =========
if ENABLE_IG_POSTING:
    from instagram_client import create_container, poll_status, publish_container
else:
    log.warning("Running in MOCK mode (ENABLE_IG_POSTING=false). No real uploads will be made.")
    from mock_instagram_client import create_container, poll_status, publish_container

# ========= Caption Generation from TITLE (ENGLISH) =========
def gen_caption_tags_from_title(title: str, context: Dict[str, Any], lang="en") -> Dict[str, str]:
    """
    Generate caption + hashtags from title (final result must not contain any URLs).
    English version: casual, friendly, slightly witty, emojis ok.
    """
    def _remove_links(text: str) -> str:
        # Remove common URLs (http/https/www) + clean up spacing
        text = re.sub(r'https?://\S+|www\.\S+', '', text)
        text = re.sub(r"[ \t]+", " ", text)
        text = re.sub(r"\n{3,}", "\n\n", text)
        return text.strip()

    def _fallback():
        base = (title or context.get("tag","")).strip() or "New video!"
        caption = (
            f"{base} 😄\n\n"
            f"Drop a comment if you agree 👇 and follow for more! 🚀"
        )
        words = re.findall(r"[A-Za-z0-9]+", base.lower())
        uniq = []
        for w in words:
            if len(w) < 3:
                continue
            if w not in uniq:
                uniq.append(w)

        # 8–12 tags; keep some defaults
        tags = ["#reels", "#viral", "#fyp", "#trending", "#AIVideo"]
        tags = " ".join(["#" + w for w in uniq[:7]] + tags)
        return {"caption": _remove_links(caption), "hashtags": _remove_links(tags)}

    if not ENABLE_CAPTION_GEN or not (_aoai_available and AZURE_OPENAI_ENDPOINT and AZURE_OPENAI_API_KEY and AZURE_OPENAI_DEPLOYMENT):
        return _fallback()

    try:
        client = AzureOpenAI(
            api_key=AZURE_OPENAI_API_KEY,
            api_version=AZURE_OPENAI_API_VERSION,
            azure_endpoint=AZURE_OPENAI_ENDPOINT,
        )

        # Force English output + no links
        prompt = f"""
You are an Instagram Reels copywriter.
Write in ENGLISH. Style: casual, friendly, slightly witty, add a few emojis.
Make: max 2 sentences + 1 CTA line encouraging comment/share/like.
DO NOT include any URLs/links (no http/https/www, no "link in bio").
Hashtags: put 8-12 relevant hashtags (space-separated).
Always include #AIVideo.
Use keywords from the title for hashtags.

Title: {title}
Optional context: {json.dumps(context, ensure_ascii=False)}

Reply as STRICT JSON only:
{{"caption":"...","hashtags":"#tag1 #tag2 ..."}}
"""
        resp = client.chat.completions.create(
            model=AZURE_OPENAI_DEPLOYMENT,
            messages=[{"role": "user", "content": prompt}],
            temperature=0.7,
            max_tokens=350,
        )
        text = (resp.choices[0].message.content or "").strip()
        try:
            data = json.loads(re.search(r"\{.*\}", text, re.S).group(0))
            caption = _remove_links(str(data.get("caption", "")).strip())
            hashtags = _remove_links(str(data.get("hashtags", "")).strip())
            return {"caption": caption, "hashtags": hashtags}
        except Exception:
            caption = _remove_links(text)
            return {"caption": caption, "hashtags": ""}
    except Exception as e:
        logging.exception(f"Caption gen failed: {e}")
        return _fallback()

# ========= Row Selection =========
def find_next_row_for_account(rows: List[List[str]], handle: str) -> Optional[int]:
    for i in range(2, len(rows) + 1):
        row = normalize_row(rows[i - 1])
        acc = row[IDX["account_handle"]].strip()
        url = row[IDX["video_url"]].strip()
        status = row[IDX["status"]].strip().upper()
        if acc == handle and url and (status == "" or status == "READY"):
            return i
    return None

# ========= Main =========
def main():
    if not ACCOUNT_MAP:
        raise SystemExit("ACCOUNTS_JSON tidak berisi akun valid (butuh minimal 'handle').")

    if ENABLE_IG_POSTING:
        for h, a in ACCOUNT_MAP.items():
            miss = [k for k in ("ig_user_id", "page_access_token") if not a.get(k)]
            if miss:
                raise SystemExit(f"Akun {h} missing {miss} saat ENABLE_IG_POSTING=true.")

    rows = read_all_rows()
    if not rows:
        log.info("Sheet kosong atau tab tidak ada.")
        return

    header = [h.strip() for h in rows[0]]
    if header != HEADER:
        want = ", ".join(HEADER)
        got = ", ".join(header)
        raise SystemExit(
            f"Header Sheet '{SHEET_NAME}' tidak sesuai.\nHarus 18 kolom:\n{want}\nSekarang:\n{got}"
        )

    slot = current_slot_wib()

    for handle, acc in ACCOUNT_MAP.items():
        row_idx = find_next_row_for_account(rows, handle)
        if not row_idx:
            log.info(f"{handle}: tidak ada baris READY. Lewati.")
            continue

        row = normalize_row(rows[row_idx - 1])

        title = row[IDX["title"]].strip()
        video_url = row[IDX["video_url"]].strip()
        content_tag = row[IDX["content_tag"]].strip()

        # For the global/English repo: default to English unless explicitly provided
        lang = (row[IDX["lang"]].strip() or acc.get("language", "en") or "en").lower()

        ig_user_id = acc.get("ig_user_id", "")
        token = acc.get("page_access_token", "")

        if not is_video_url_ok(video_url):
            row[IDX["status"]] = "FAILED"
            row[IDX["error_message"]] = "Video URL is not accessible/streamable as a video (mp4/stream)."
            update_row(row_idx, row)
            log.error(f"{handle}: invalid/unstable video_url: {video_url}")
            # If live posting is enabled, you may want to fail fast:
            if ENABLE_IG_POSTING:
                raise SystemExit(1)
            continue

        idem = idempotency_key(handle, video_url, slot)
        run_id = f"{now_utc_iso()}-{handle}".replace(" ", "")

        # Lock row
        row[IDX["status"]] = "QUEUED"
        row[IDX["run_id"]] = run_id
        row[IDX["ig_user_id"]] = ig_user_id
        row[IDX["scheduler_slot"]] = slot
        row[IDX["idempotency_key"]] = idem
        update_row(row_idx, row)

        try:
            ctx = {"handle": handle, "slot": slot, "tag": content_tag, "video_url": video_url}
            cap = gen_caption_tags_from_title(title=title or content_tag, context=ctx, lang=lang)

            # Ensure caption contains NO links
            caption_only = cap["caption"].strip()
            hashtags_only = cap.get("hashtags", "").strip()

            caption_final = (caption_only + ("\n\n" + hashtags_only if hashtags_only else "")).strip()

            creation_id = create_container(ig_user_id, token, video_url, caption_final)
            poll_status(creation_id, token)
            pub = publish_container(ig_user_id, token, creation_id)

            row[IDX["status"]] = "PUBLISHED"
            row[IDX["caption_generated"]] = caption_only
            row[IDX["hashtags"]] = hashtags_only
            row[IDX["creation_id"]] = creation_id
            row[IDX["ig_media_id"]] = pub.get("media_id", "")
            row[IDX["permalink"]] = pub.get("permalink", "")
            row[IDX["published_at"]] = now_utc_iso()
            row[IDX["error_message"]] = ""
            row[IDX["retries"]] = "0"
            update_row(row_idx, row)
            log.info(f"{handle} published: {row[IDX['permalink']] or '(mock)'}")

        except Exception as e:
            row[IDX["status"]] = "FAILED"
            row[IDX["error_message"]] = unwrap_retry_error(e)
            try:
                row[IDX["retries"]] = str(int(row[IDX["retries"]] or "0") + 1)
            except Exception:
                row[IDX["retries"]] = "1"
            update_row(row_idx, row)
            log.exception(f"Failed {handle}: {row[IDX['error_message']]}")

            # IMPORTANT: fail workflow on real posting errors so Actions isn't "green but failed"
            if ENABLE_IG_POSTING:
                raise

        time.sleep(2)

if __name__ == "__main__":
    main()
