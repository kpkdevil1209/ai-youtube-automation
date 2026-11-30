import os, re, json, time, pickle, base64
from datetime import datetime, timezone
from pathlib import Path
from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from googleapiclient.discovery import build
from googleapiclient.http import MediaFileUpload

P = Path

def load_creds():
    raw = os.environ.get("YOUTUBE_TOKEN_PICKLE", "").strip()
    creds = None
    if raw:
        if raw.startswith("{"):
            creds = Credentials.from_authorized_user_info(json.loads(raw))
        else:
            s = re.sub(r"\s+", "", raw)
            s += "=" * (-len(s) % 4)
            try: data = base64.b64decode(s)
            except Exception: data = base64.urlsafe_b64decode(s)
            creds = Credentials.from_authorized_user_info(json.loads(data)) if data.lstrip().startswith(b"{") else pickle.loads(data)
    elif P("token.pickle").exists():
        creds = pickle.loads(P("token.pickle").read_bytes())
    if not creds: raise RuntimeError("Missing YOUTUBE_TOKEN_PICKLE")
    if not creds.valid:
        if creds.expired and creds.refresh_token: creds.refresh(Request())
        else: raise RuntimeError("YouTube token invalid/expired and cannot refresh")
    return creds

def load_json(path, default):
    try: return json.loads(P(path).read_text(encoding="utf-8")) if P(path).exists() else default
    except Exception: return default

def update_state(vid, title, topic, comment_txt):
    uv = load_json("uploaded_videos.json", [])
    if isinstance(uv, dict): uv = uv.get("videos", [])
    uv.append({"video_id": vid, "title": title, "topic": topic, "url": f"https://youtube.com/shorts/{vid}", "pinned_comment": comment_txt, "uploaded_at": datetime.now(timezone.utc).isoformat()})
    P("uploaded_videos.json").write_text(json.dumps(uv[-200:], indent=2))
    ph = load_json("posted_history.json", [])
    if isinstance(ph, dict):
        lst = ph.setdefault("topics", [])
        if topic not in lst: lst.append(topic)
    elif isinstance(ph, list):
        if topic not in [x.get("topic") if isinstance(x, dict) else x for x in ph]: ph.append(topic)
    P("posted_history.json").write_text(json.dumps(ph, indent=2))

def main():
    vid_path = "final_output.mp4" if P("final_output.mp4").exists() else "final_video.mp4"
    if not P(vid_path).exists(): raise RuntimeError("No final video found for upload")
    sc = load_json("current_script.json", {})
    tr = load_json("trending_topic.json", {})
    topic = str(sc.get("topic") or tr.get("topic") or "Unexplained Science Mystery").strip()
    raw_title = re.sub(r"[\r\n#]+", " ", str(sc.get("title") or topic)).strip()
    title = raw_title[:62].strip()
    if "#short" not in title.lower(): title = f"{title} #Shorts"
    title = title[:95]
    raw_tags = [re.sub(r"[^a-zA-Z0-9 ]", "", str(t)).strip().lower() for t in (sc.get("tags") or []) if t]
    tags = list(dict.fromkeys([t for t in raw_tags + ["shorts", "science", "facts", "3d animation", "did you know"] if t]))[:15]
    desc_base = str(sc.get("description") or topic).strip()
    loop_q = str(sc.get("pinned_comment") or "Watch the first 2 seconds again closely.").strip()
    htags = " ".join(f"#{t.replace(' ', '')}" for t in tags[:4] if t != "shorts")
    desc = f"{desc_base}\n\n{loop_q}\n\n#Shorts {htags}".strip()[:4800]
    yt = build("youtube", "v3", credentials=load_creds())
    body = {
        "snippet": {"title": title, "description": desc, "tags": tags, "categoryId": "27", "defaultLanguage": "en", "defaultAudioLanguage": "en"},
        "status": {"privacyStatus": "public", "selfDeclaredMadeForKids": False, "containsSyntheticMedia": True},
    }
    media = MediaFileUpload(vid_path, mimetype="video/mp4", chunksize=1024 * 1024, resumable=True)
    req = yt.videos().insert(part="snippet,status", body=body, media_body=media)
    resp = None
    for tries in range(5):
        try:
            while resp is None:
                st, resp = req.next_chunk()
                if st: print(f"[UPLOAD] {int(st.progress() * 100)}%")
            break
        except Exception as e:
            if tries == 4: raise
            print(f"[UPLOAD RETRY {tries+1}] {e}"); time.sleep(4 * (tries + 1))
    vid = resp["id"]
    print(f"[UPLOAD SUCCESS] https://youtube.com/shorts/{vid} | {title}")
    try:
        yt.commentThreads().insert(part="snippet", body={"snippet": {"videoId": vid, "topLevelComment": {"snippet": {"textOriginal": loop_q}}}}).execute()
        print("[COMMENT] Top engagement comment posted")
    except Exception as e:
        print(f"[COMMENT WARN] Skipped (check OAuth scope): {e}")
    update_state(vid, title, topic, loop_q)

if __name__ == "__main__":
    main()
