import json, os, re, subprocess, sys

def find_video():
    for p in ("final_output.mp4", "final_short.mp4", "final_video.mp4"):
        if os.path.exists(p):
            return p
    return None

def run_qa():
    vid = find_video()
    if not vid:
        print("QA FAIL: No final video file found")
        return 1
    sz = os.path.getsize(vid)
    if sz < 500_000:
        print(f"QA FAIL: File too small ({sz} bytes)")
        return 1

    probe = subprocess.run(
        ["ffprobe", "-v", "quiet", "-print_format", "json", "-show_streams", "-show_format", vid],
        capture_output=True, text=True, check=True
    )
    info = json.loads(probe.stdout)
    streams = info.get("streams", [])
    vstreams = [x for x in streams if x.get("codec_type") == "video"]
    astreams = [x for x in streams if x.get("codec_type") == "audio"]
    if not vstreams or not astreams:
        print("QA FAIL: Missing video or audio stream")
        return 1

    w = int(vstreams[0].get("width", 0))
    h = int(vstreams[0].get("height", 0))
    dur = float(info.get("format", {}).get("duration", 0.0))
    if w != 1080 or h != 1920:
        print(f"QA FAIL: Invalid resolution {w}x{h}, expected 1080x1920")
        return 1
    if not (20.0 <= dur <= 55.0):
        print(f"QA FAIL: Duration {dur:.2f}s out of 20..55s Shorts range")
        return 1

    vol = subprocess.run(
        ["ffmpeg", "-i", vid, "-af", "volumedetect", "-f", "null", "-"],
        capture_output=True, text=True
    )
    m = re.search(r"mean_volume:\s*([-\d.]+)\s*dB", vol.stderr)
    mean_db = float(m.group(1)) if m else -99.0
    if mean_db < -34.0:
        print(f"QA FAIL: Audio too quiet/silent ({mean_db} dB)")
        return 1

    if os.path.exists("upload_meta.json"):
        meta = json.load(open("upload_meta.json", "r", encoding="utf-8"))
        title = meta.get("title", "")
        script = meta.get("script", "")
        if "#shorts" in title.lower():
            print("QA FAIL: #Shorts leaked into title")
            return 1
        if re.search(r"\[(EXT|INT)\]", script) or re.search(r"\b(Narrator|Voiceover):", script, re.I):
            print("QA FAIL: Prompt/speaker tag leaked into script")
            return 1

    print(f"QA PASS: {vid} | {w}x{h} | {dur:.2f}s | {sz/1e6:.2f}MB | mean_vol={mean_db} dB")
    return 0

if __name__ == "__main__":
    sys.exit(run_qa())
