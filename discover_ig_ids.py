#!/usr/bin/env python3
import os, sys, requests, json

GRAPH = "https://graph.facebook.com/v20.0"

def req(method, path, params=None, token=None):
    url = f"{GRAPH}/{path.lstrip('/')}"
    params = params or {}
    if token:
        params["access_token"] = token
    r = requests.request(method, url, params=params, timeout=60)
    if not r.ok:
        raise SystemExit(f"[HTTP {r.status_code}] {r.text}")
    return r.json()

def get_pages(long_lived_user_token):
    pages = []
    path = "me/accounts"
    params = {"limit": 100, "fields": "id,name,access_token"}
    while True:
        data = req("GET", path, params=params, token=long_lived_user_token)
        for p in data.get("data", []):
            pages.append({
                "page_id": p["id"],
                "page_name": p.get("name"),
                "page_access_token": p.get("access_token")
            })
        paging = data.get("paging", {})
        if not paging.get("next"):
            break
        r = requests.get(paging["next"], timeout=60)
        if not r.ok:
            break
        data = r.json()
        for p in data.get("data", []):
            pages.append({
                "page_id": p["id"],
                "page_name": p.get("name"),
                "page_access_token": p.get("access_token")
            })
        if "next" not in data.get("paging", {}):
            break
    return pages

def get_connected_ig(page_id, page_access_token):
    data = req("GET", f"{page_id}", params={"fields": "connected_instagram_account"}, token=page_access_token)
    ig = (data.get("connected_instagram_account") or {})
    ig_user_id = ig.get("id")
    if not ig_user_id:
        return None, None
    data2 = req("GET", f"{ig_user_id}", params={"fields": "username"}, token=page_access_token)
    return ig_user_id, data2.get("username")

def main():
    token = os.getenv("FB_LONG_LIVED_USER_TOKEN") or (sys.argv[1] if len(sys.argv) > 1 else None)
    if not token:
        print("Usage: FB_LONG_LIVED_USER_TOKEN=<token> python discover_ig_ids.py", file=sys.stderr)
        sys.exit(1)

    print("Fetching pages...")
    pages = get_pages(token)
    if not pages:
        sys.exit("No pages found. Ensure permissions: pages_show_list.")

    rows = []
    for p in pages:
        pid = p["page_id"]
        ptoken = p["page_access_token"]
        if not ptoken:
            print(f"Warn: page {pid} missing page_access_token. Check permissions.", file=sys.stderr)
            continue
        ig_user_id, username = get_connected_ig(pid, ptoken)
        rows.append({
            "page_id": pid,
            "page_name": p["page_name"],
            "page_access_token": ptoken,
            "ig_user_id": ig_user_id or "",
            "ig_username": username or ""
        })

    print("\n=== Results (copy to sheet `accounts`) ===")
    print("account_handle,ig_user_id,page_id,page_name")
    for r in rows:
        handle = f"@{r['ig_username']}" if r["ig_username"] else ""
        print(f"{handle},{r['ig_user_id']},{r['page_id']},{r['page_name']}")

    accounts = []
    for r in rows:
        if r["ig_user_id"] and r["page_access_token"]:
            accounts.append({
                "handle": f"@{r['ig_username']}" if r["ig_username"] else "<HANDLE>",
                "ig_user_id": r["ig_user_id"],
                "page_access_token": r["page_access_token"],
                "language": "id"
            })
    helper = {"timezone":"Asia/Jakarta", "post_times_wib":["09:00","18:00"], "accounts": accounts}
    print("\n=== ACCOUNTS_JSON (template) ===")
    print(json.dumps(helper, ensure_ascii=False, indent=2))

if __name__ == "__main__":
    main()
