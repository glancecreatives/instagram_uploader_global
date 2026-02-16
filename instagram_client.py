import requests
from tenacity import retry, stop_after_attempt, wait_exponential, retry_if_exception_type

GRAPH_BASE = "https://graph.facebook.com/v20.0"

class IGError(Exception):
    pass

def _req(method, url, **kwargs):
    timeout = kwargs.pop("timeout", 60)
    r = requests.request(method, url, timeout=timeout, **kwargs)
    if not r.ok:
        raise IGError(f"{r.status_code} {r.text}")
    return r.json()

@retry(stop=stop_after_attempt(3), wait=wait_exponential(multiplier=2, min=2, max=30),
       retry=retry_if_exception_type(IGError))
def create_container(ig_user_id: str, token: str, video_url: str, caption: str) -> str:
    url = f"{GRAPH_BASE}/{ig_user_id}/media"
    payload = {
        "media_type": "REELS",
        "video_url": video_url,
        "caption": caption,
        "access_token": token
    }
    return _req("POST", url, data=payload)["id"]

def poll_status(creation_id: str, token: str, max_wait=600):
    import time
    start = time.time()
    while True:
        data = _req("GET", f"{GRAPH_BASE}/{creation_id}", params={
            "fields": "status_code,status",
            "access_token": token
        })
        status = data.get("status_code") or data.get("status")
        if status in ("FINISHED", "FINISH"):
            return
        if status in ("ERROR", "FAILED"):
            raise IGError(f"Upload failed: {data}")
        if time.time() - start > max_wait:
            raise IGError(f"Timeout waiting container: {data}")
        time.sleep(5)

@retry(stop=stop_after_attempt(3), wait=wait_exponential(multiplier=2, min=2, max=30),
       retry=retry_if_exception_type(IGError))
def publish_container(ig_user_id: str, token: str, creation_id: str):
    url = f"{GRAPH_BASE}/{ig_user_id}/media_publish"
    data = _req("POST", url, data={"creation_id": creation_id, "access_token": token})
    media_id = data.get("id")
    info = _req("GET", f"{GRAPH_BASE}/{media_id}", params={
        "fields":"permalink,media_type,media_product_type",
        "access_token": token
    })
    return {"media_id": media_id, "permalink": info.get("permalink")}
