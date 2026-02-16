import uuid

def create_container(ig_user_id: str, token: str, video_url: str, caption: str) -> str:
    return f"MOCK_CONTAINER_{uuid.uuid4().hex[:12]}"

def poll_status(creation_id: str, token: str, max_wait=600):
    return None

def publish_container(ig_user_id: str, token: str, creation_id: str):
    media_id = f"MOCK_MEDIA_{uuid.uuid4().hex[:12]}"
    permalink = f"https://instagram.com/reel/{uuid.uuid4().hex[:8]}"  # fake
    return {"media_id": media_id, "permalink": permalink}
