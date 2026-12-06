import os, re, json, base64, pickle
from datetime import datetime, timezone
from google.auth.transport.requests import Request
from googleapiclient.discovery import build
from googleapiclient.http import MediaFileUpload

def load_creds():
    raw = os.environ.get("YOUTUBE_TOKEN_PICKLE", "").strip()
    if not raw: raise RuntimeError("YOUTUBE_TOKEN_PICKLE missing")
    creds = pickle.loads(base64.b64decode(raw))
    if creds.expired and creds.refresh_token: creds.refresh(Request())
    return creds

def load_json(path, default):
    if os.path.exists(path):
        try: return json.load(open(path, encoding="utf-8"))
        except Exception: pass
    return default

def main():
    vpath = next((f for f in ("final_output.mp4", "final_short.mp4", "final_video.mp4") if os.path.exists(f)), None)
    if not vpath: raise RuntimeError("No output mp4 found")
    sc = load_json("current_script.json", {})
    up = load_json("uploaded_videos.json", [])
    ep = len(up) + 1
    title = re.sub(r"#shorts?\b", "", str(sc.get("title") or sc.get("topic") or "What Happens Inside Your Body"), flags=re.I).strip(" -|")[:72] or "What Happens Inside Your Body"
    raw_desc = str(sc.get("description") or sc.get("topic") or title).strip()
    desc = f"Body Anomaly File #{ep:03d} — {raw_desc}"
    if "#shorts" not in desc.lower(): desc += "\n\n#Shorts #Science #Anatomy #WhatIf #3DAnimation"
    tags = [str(t).strip("#") for t in (sc.get("tags") or ["shorts", "science", "anatomy", "whatif", "humanbody", "3danimation"])][:15]

    yt = build("youtube", "v3", credentials=load_creds())
    body = {
        "snippet": {"title": title, "description": desc[:4800], "tags": tags, "categoryId": "27", "defaultLanguage": "en", "defaultAudioLanguage": "en"},
        "status": {"privacyStatus": "private", "selfDeclaredMadeForKids": False, "containsSyntheticMedia": True}
    }
    req = yt.videos().insert(part="snippet,status", body=body, media_body=MediaFileUpload(vpath, chunksize=4 * 1024 * 1024, resumable=True, mimetype="video/mp4"))
    resp = None
    while resp is None:
        st, resp = req.next_chunk()
        if st: print(f"Upload: {int(st.progress() * 100)}%")
    vid = resp["id"]
    print(f"[UPLOAD PRIVATE SUCCESS] id={vid} ep={ep} lang=en title={title}")

    try:
        q = sc.get("question") or f"Be honest — have you ever done this without knowing what happens inside? ({title})"
        yt.commentThreads().insert(part="snippet", body={"snippet": {"videoId": vid, "topLevelComment": {"snippet": {"textOriginal": q}}}}).execute()
    except Exception as e:
        print("Comment note:", e)

    up.append({"id": vid, "ep": ep, "title": title, "topic": sc.get("topic", title), "privacy": "private", "lang": "en", "ts": datetime.now(timezone.utc).isoformat()})
    json.dump(up[-200:], open("uploaded_videos.json", "w", encoding="utf-8"), indent=2)
    hist = load_json("posted_history.json", [])
    tkey = str(sc.get("topic") or title).strip()
    if tkey and tkey not in hist: hist.append(tkey)
    json.dump(hist[-300:], open("posted_history.json", "w", encoding="utf-8"), indent=2)

if __name__ == "__main__":
    main()
