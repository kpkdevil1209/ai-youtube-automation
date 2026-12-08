import datetime, json, os, pickle, re, sys
from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from googleapiclient.discovery import build
from googleapiclient.http import MediaFileUpload

SCOPES = ["https://www.googleapis.com/auth/youtube.upload"]

def get_youtube_client():
    creds = None
    pkl_path = "/tmp/secret_token.pickle" if os.path.exists("/tmp/secret_token.pickle") else ("token.pickle" if os.path.exists("token.pickle") else None)
    if pkl_path:
        with open(pkl_path, "rb") as f:
            creds = pickle.load(f)
        if not creds.valid:
            if creds.expired and creds.refresh_token:
                creds.refresh(Request())
                with open(pkl_path, "wb") as f:
                    pickle.dump(creds, f)
            else:
                raise RuntimeError("token.pickle expired/revoked; regenerate fresh token.pickle locally")
    elif os.path.exists("token.json"):
        creds = Credentials.from_authorized_user_file("token.json", SCOPES)
        if not creds.valid and creds.expired and creds.refresh_token:
            creds.refresh(Request())
            open("token.json", "w", encoding="utf-8").write(creds.to_json())
    else:
        raise FileNotFoundError("Missing TOKEN_PICKLE secret or token.pickle file")
    return build("youtube", "v3", credentials=creds)

def load_meta():
    if os.path.exists("upload_meta.json"):
        return json.load(open("upload_meta.json", "r", encoding="utf-8"))
    return {
        "episode": 1,
        "topic": "Inside The Human Body",
        "title": "What Happens Inside Your Body",
        "question": "Did you know your body does this automatically?",
        "tags": ["anatomy", "humanbody", "3danimation", "science", "medicalfacts"]
    }

def build_tags(raw_tags):
    base = ["anatomy", "human body", "3d animation", "medical facts", "science shorts"]
    seen, out, total_len = set(), [], 0
    for t in list(raw_tags or []) + base:
        t = re.sub(r"[^a-zA-Z0-9 ]", "", str(t)).strip()
        if not t or t.lower() in seen:
            continue
        if total_len + len(t) + 2 > 440:
            break
        seen.add(t.lower())
        out.append(t)
        total_len += len(t) + 2
    return out

def main():
    vid = next((p for p in ("final_output.mp4", "final_short.mp4", "final_video.mp4") if os.path.exists(p)), None)
    if not vid:
        raise FileNotFoundError("Missing final video for upload")

    meta = load_meta()
    ep = int(meta.get("episode", 1))
    clean_title = re.sub(r"#shorts\b", "", str(meta.get("title", "Body Anomaly")), flags=re.I).strip()[:92]
    question = str(meta.get("question", "What shocked you most?")).strip()
    desc = (
        f"Body Anomaly File #{ep:03d}\n\n"
        f"{question}\n\n"
        "3D medical cutaway simulation visualizing real human anatomy and extreme physiological reactions.\n\n"
        "#Anatomy #HumanBody #3DAnimation #MedicalFacts #ScienceFacts"
    )

    youtube = get_youtube_client()
    body = {
        "snippet": {
            "title": clean_title,
            "description": desc,
            "tags": build_tags(meta.get("tags")),
            "categoryId": "27",
            "defaultLanguage": "en",
            "defaultAudioLanguage": "en"
        },
        "status": {
            "privacyStatus": "private",
            "selfDeclaredMadeForKids": False,
            "containsSyntheticMedia": True
        }
    }

    media = MediaFileUpload(vid, chunksize=8*1024*1024, resumable=True, mimetype="video/mp4")
    req = youtube.videos().insert(part="snippet,status", body=body, media_body=media)
    resp = None
    while resp is None:
        status, resp = req.next_chunk()
        if status:
            print(f"Upload progress: {int(status.progress() * 100)}%")

    vid_id = resp.get("id", "")
    print(f"[UPLOAD PRIVATE SUCCESS] id={vid_id} lang=en title={clean_title}")
    print(f"[PIN THIS COMMENT AFTER PUBLISH] {question}")

    hist = []
    if os.path.exists("posted_history.json"):
        try:
            hist = json.load(open("posted_history.json", "r", encoding="utf-8"))
        except Exception:
            hist = []
    hist.append({
        "episode": ep,
        "topic": meta.get("topic", clean_title),
        "title": clean_title,
        "video_id": vid_id,
        "uploaded_at": datetime.datetime.utcnow().isoformat() + "Z"
    })
    json.dump(hist[-200:], open("posted_history.json", "w", encoding="utf-8"), indent=2)

if __name__ == "__main__":
    try:
        main()
    except Exception as e:
        print("UPLOAD ERROR:", e)
        sys.exit(1)
