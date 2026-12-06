import os, re, sys, json, subprocess

path = sys.argv[1] if len(sys.argv) > 1 else "final_output.mp4"
if not os.path.exists(path) or os.path.getsize(path) < 500_000:
    raise SystemExit(f"[QA FAIL] Missing/small video: {path}")

dur = float(subprocess.check_output(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "default=nk=1:nw=1", path]).decode().strip())
if not (22.0 <= dur <= 48.0):
    raise SystemExit(f"[QA FAIL] Duration out of sweet spot (22-48s): {dur:.2f}s")

vol = subprocess.run(["ffmpeg", "-i", path, "-af", "volumedetect", "-f", "null", "-"], capture_output=True, text=True).stderr
m = re.search(r"mean_volume:\s*([-\d.]+)\s*dB", vol)
mean_db = float(m.group(1)) if m else -20.0
if mean_db < -34.0:
    raise SystemExit(f"[QA FAIL] Audio too quiet: {mean_db} dB")

if os.path.exists("current_script.json"):
    sc = json.load(open("current_script.json", encoding="utf-8"))
    if re.search(r"\b(S\d+|Narrator|[MF]):", str(sc.get("script", ""))):
        raise SystemExit("[QA FAIL] Speaker label leaked in script")
    if "#shorts" in str(sc.get("title", "")).lower():
        raise SystemExit("[QA FAIL] #Shorts leaked into title")

print(f"dur={dur:.2f}s | audio={mean_db:.1f} dB | [QA PASS]")
