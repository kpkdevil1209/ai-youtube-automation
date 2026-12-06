import os, re, sys, json, time, shutil, difflib, importlib.util, subprocess, urllib.request

REPO = "kpkdevil1209/ai-youtube-automation"
CATS = ["EVERYDAY_BODY_PANIC", "EXTREME_HYPOTHETICAL", "SURVIVAL_MECHANICS", "FORENSIC_MYSTERY"]
VAGUE_RE = re.compile(r"\b(20\d\d|19\d\d|century|breakthrough|journey|year of|secret of life|ancient mystery)\b", re.I)

def sh(cmd):
    return subprocess.run(cmd, check=True)

def ollama_ask(prompt, temp=0.8):
    req = urllib.request.Request(
        "http://127.0.0.1:11434/api/generate",
        data=json.dumps({"model": "qwen2.5:14b", "prompt": prompt, "format": "json", "stream": False, "options": {"temperature": temp}}).encode(),
        headers={"Content-Type": "application/json"},
    )
    with urllib.request.urlopen(req, timeout=180) as r:
        return json.loads(json.loads(r.read().decode())["response"])

def load_s34():
    raw_url = f"https://raw.githubusercontent.com/{REPO}/main/kaggle_render/render_stage34.py?t={int(time.time())}"
    try:
        code = urllib.request.urlopen(raw_url, timeout=30).read().decode("utf-8")
    except Exception:
        api = json.loads(urllib.request.urlopen(f"https://api.github.com/repos/{REPO}/contents/kaggle_render/render_stage34.py", timeout=30).read().decode())
        import base64; code = base64.b64decode(api["content"]).decode("utf-8")
    open("/tmp/render_stage34.py", "w", encoding="utf-8").write(code)
    spec = importlib.util.spec_from_file_location("render_stage34", "/tmp/render_stage34.py")
    mod = importlib.util.module_from_spec(spec); spec.loader.exec_module(mod)
    return mod.stage3_render, mod.stage4_assemble

def _hist():
    for p in ("/kaggle/input/devil-insanity-assets/posted_history.json", "posted_history.json"):
        if os.path.exists(p):
            try: return [str(x).lower() for x in json.load(open(p, encoding="utf-8"))]
            except Exception: pass
    return []

def invent_topic(hist):
    cat = CATS[int(time.time()) % len(CATS)]
    avoid = ", ".join(hist[-25:])
    for t in range(6):
        try:
            res = ollama_ask(f"Pick ONE viral Zack D. Films YouTube Short idea in category {cat}. Must be an intense relatable human-body panic, everyday hidden danger, or extreme medical hypothetical (e.g. holding a sneeze, danger-triangle pimple, cracking neck, swallowing gum/magnet, sleeping with wet hair/lenses, energy drinks). NO dates/years/poetic trivia. Avoid similar to: [{avoid}]. Return JSON: {{\"topic\":\"...\",\"title\":\"... (under 68 chars, NO #Shorts)\"}}", temp=0.75 + t * 0.08)
            tp = str(res.get("topic", "")).strip(); ti = re.sub(r"#shorts?\b", "", str(res.get("title", tp)), flags=re.I).strip()
            if not tp or VAGUE_RE.search(tp) or VAGUE_RE.search(ti): continue
            if any(difflib.SequenceMatcher(None, tp.lower(), h).ratio() > 0.60 for h in hist): continue
            print(f"Invented [{cat}]: {tp}"); return {"topic": tp, "title": ti[:70], "category": cat}
        except Exception as e:
            print("Topic retry:", e)
    raise RuntimeError("Topic invention failed")

def stage1_script():
    if not shutil.which("ollama"): sh(["bash", "-c", "curl -fsSL https://ollama.com/install.sh | sh"])
    subprocess.Popen(["ollama", "serve"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    for _ in range(25):
        try: urllib.request.urlopen("http://127.0.0.1:11434/api/tags", timeout=2).read(); break
        except Exception: time.sleep(1)
    sh(["ollama", "pull", "qwen2.5:14b"])
    meta = invent_topic(_hist())
    for attempt in range(5):
        try:
            d = ollama_ask(f"Write a viral 30-second Zack D. Films 3D anatomy Short about: {meta['topic']}. STRICT RULES: 1) Start in 2nd-person ('you/your') in the VERY FIRST SECOND with an instant shock premise (NO greetings, NO dates, NO intro). 2) Use 4 escalating beats with micro-cliffhangers every 5s ('but that is not the worst part...', 'instead...'). 3) Pack visceral physical sensations (pressure spikes, vessels swell, heart slams, nerve tears). 4) Deliver concrete cause->effect medical payoff and end with a sentence that loops back cleanly into sentence 1 (NEVER say like/subscribe). 5) Return 75-92 total spoken words, NO speaker labels (no S1:, Narrator:), and EXACTLY 12 sequential visual_prompts matching the spoken sentence order: prefix external human shots with '[EXT] ' and internal body/organ/cellular shots with '[INT] ' naming the exact organ, tissue, vessel, or physical mechanism happening inside (e.g. '[INT] swollen carotid artery pressing against cervical vertebrae', '[EXT] man gripping his chest in sudden panic'). Return JSON: {{\"script\":\"...\",\"description\":\"2-line hook\",\"tags\":[\"shorts\",\"science\",\"anatomy\",\"whatif\",\"3danimation\"],\"question\":\"1 relatable comment-bait question\",\"visual_prompts\":[12 items],\"hero_shots\":[1,4,8]}}", temp=0.65 + attempt * 0.06)
            sc = re.sub(r"\b(S\d+|Narrator|Host|[MF]):\s*", "", str(d.get("script", ""))).strip()
            sc = re.sub(r"\[[^\]]*\]", "", sc).strip()
            wc = len(sc.split()); vp = list(d.get("visual_prompts") or [])[:12]
            print(f"S1 try {attempt}: wc={wc} vp={len(vp)}")
            if 68 <= wc <= 105 and len(vp) == 12 and not VAGUE_RE.search(sc):
                out = {"topic": meta["topic"], "title": meta["title"], "category": meta["category"], "script": sc, "description": str(d.get("description", meta["topic"])), "tags": d.get("tags", ["shorts", "science", "anatomy"]), "question": str(d.get("question", "Have you ever done this without knowing what happens inside?")), "visual_prompts": vp, "hero_shots": d.get("hero_shots", [1, 4, 8])}
                json.dump(out, open("/kaggle/working/current_script.json", "w", encoding="utf-8"), indent=2)
                subprocess.run(["pkill", "-f", "ollama"], stderr=subprocess.DEVNULL)
                return out
        except Exception as e:
            print("S1 retry:", e)
    raise RuntimeError("Stage 1 script generation failed")

def stage2_audio(s):
    if not os.path.exists("/tmp/cb_venv/bin/python"):
        sh([sys.executable, "-m", "pip", "install", "-q", "uv"])
        sh([sys.executable, "-m", "uv", "venv", "/tmp/cb_venv", "--python", "3.11"])
        sh([sys.executable, "-m", "uv", "pip", "install", "--python", "/tmp/cb_venv/bin/python", "torch", "torchaudio"])
        sh([sys.executable, "-m", "uv", "pip", "install", "--python", "/tmp/cb_venv/bin/python", "numpy<2.0", "setuptools<81", "resemble-perth", "s3tokenizer", "transformers", "diffusers", "conformer", "safetensors", "librosa", "soundfile"])
        sh([sys.executable, "-m", "uv", "pip", "install", "--python", "/tmp/cb_venv/bin/python", "chatterbox-tts", "--no-deps"])
    tts_py = r'''import re, json, torch, numpy as np, soundfile as sf
from chatterbox.tts import ChatterboxTTS
sc = json.load(open("/kaggle/working/current_script.json", encoding="utf-8"))["script"]
parts = [p.strip() for p in re.split(r"(?<=[.!?])\s+", sc) if p.strip()]
chunks, buf = [], ""
for p in parts:
    if len(buf) + len(p) < 185: buf = (buf + " " + p).strip()
    else:
        if buf: chunks.append(buf)
        buf = p
if buf: chunks.append(buf)
m = ChatterboxTTS.from_pretrained(device="cuda" if torch.cuda.is_available() else "cpu")
sr = m.sr; gap = np.zeros(int(0.05 * sr), dtype=np.float32); audio = []; meta = []; t = 0.0
for c in chunks:
    w = m.generate(c, exaggeration=0.65, cfg_weight=0.5).squeeze().detach().cpu().numpy().astype(np.float32)
    nz = np.where(np.abs(w) > 0.012)[0]
    if len(nz): w = w[max(0, nz[0] - 400):min(len(w), nz[-1] + 400)]
    dur = len(w) / sr; meta.append({"text": c, "start": round(t, 3), "end": round(t + dur, 3)})
    audio.extend([w, gap]); t += dur + len(gap) / sr
sf.write("/tmp/raw.wav", np.concatenate(audio), sr)
json.dump(meta, open("/tmp/chunks.json", "w", encoding="utf-8"))
'''
    open("/tmp/run_tts.py", "w", encoding="utf-8").write(tts_py)
    sh(["/tmp/cb_venv/bin/python", "/tmp/run_tts.py"])
    sh(["ffmpeg", "-y", "-i", "/tmp/raw.wav", "-af", "silenceremove=start_periods=1:start_threshold=-40dB:stop_periods=-1:stop_duration=0.22:stop_threshold=-40dB,apad=pad_dur=0.10", "/tmp/voice.wav"])
    d_raw = float(subprocess.check_output(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "default=nk=1:nw=1", "/tmp/raw.wav"]).decode().strip())
    d_fin = float(subprocess.check_output(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "default=nk=1:nw=1", "/tmp/voice.wav"]).decode().strip())
    print(f"Audio: raw={d_raw:.2f}s final={d_fin:.2f}s")
    return {"wav": "/tmp/voice.wav", "dur": d_fin, "chunks": json.load(open("/tmp/chunks.json", encoding="utf-8"))}

if __name__ == "__main__":
    sh(["nvidia-smi", "-L"])
    s3, s4 = load_s34()
    s = stage1_script()
    m = stage2_audio(s)
    s3(s, m)
    s4(s, m)
