import gc, glob, json, os, re, shutil, subprocess, sys, time, urllib.request

os.environ["HF_HOME"] = "/tmp/hf_cache"
os.environ["HF_HUB_CACHE"] = "/tmp/hf_cache/hub"
os.makedirs("/tmp/hf_cache/hub", exist_ok=True)

for p in [".", "/kaggle/src"] + glob.glob("/kaggle/input/*"):
    if os.path.isdir(p) and p not in sys.path:
        sys.path.insert(0, p)

def sh(cmd, check=True):
    return subprocess.run(cmd, check=check)

def find_asset(name):
    for p in glob.glob(f"/kaggle/input/*/{name}") + [name]:
        if os.path.exists(p):
            return p
    return None

def ollama_ready(timeout=45):
    t0 = time.time()
    while time.time() - t0 < timeout:
        try:
            with urllib.request.urlopen("http://127.0.0.1:11434/api/tags", timeout=2) as r:
                if r.status == 200:
                    return True
        except Exception:
            time.sleep(1.5)
    return False

def ollama_chat(prompt, keep_alive="3m"):
    payload = json.dumps({
        "model": "qwen2.5:14b",
        "messages": [{"role": "user", "content": prompt}],
        "format": "json",
        "stream": False,
        "keep_alive": keep_alive,
        "options": {"temperature": 0.85, "num_predict": 2200}
    }).encode("utf-8")
    req = urllib.request.Request("http://127.0.0.1:11434/api/chat", data=payload, headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=240) as r:
        txt = json.loads(r.read().decode("utf-8"))["message"]["content"]
    txt = re.sub(r"^```json\s*|\s*```$", "", txt.strip(), flags=re.M)
    return json.loads(txt)

def stop_ollama():
    try:
        urllib.request.urlopen(urllib.request.Request(
            "http://127.0.0.1:11434/api/generate",
            data=json.dumps({"model": "qwen2.5:14b", "keep_alive": 0}).encode("utf-8"),
            headers={"Content-Type": "application/json"}
        ), timeout=10)
    except Exception:
        pass
    sh(["ollama", "stop", "qwen2.5:14b"], check=False)
    sh(["pkill", "-9", "-f", "ollama"], check=False)
    shutil.rmtree(os.path.expanduser("~/.ollama/models"), ignore_errors=True)
    gc.collect()

def load_history():
    hp = find_asset("posted_history.json")
    if not hp:
        return []
    try:
        data = json.load(open(hp, "r", encoding="utf-8"))
        return data if isinstance(data, list) else []
    except Exception:
        return []

def is_duplicate(topic, history):
    tw = set(re.findall(r"[a-z0-9]+", topic.lower()))
    if not tw:
        return True
    for h in history:
        ht = (h.get("topic", "") + " " + h.get("title", "")).lower()
        hw = set(re.findall(r"[a-z0-9]+", ht))
        if hw and len(tw & hw) / max(len(tw), 1) >= 0.65:
            return True
    return False

def invent_topic(history):
    recent = [h.get("topic", "") or h.get("title", "") for h in history[-30:]]
    forbid = "; ".join([x for x in recent if x]) or "none"
    tp_path = find_asset("trending_topic.json")
    seed_hint = ""
    if tp_path:
        try:
            td = json.load(open(tp_path, "r", encoding="utf-8"))
            if isinstance(td, dict) and td.get("topic"):
                seed_hint = f"Optional angle inspiration (rewrite originally): {td['topic']}. "
        except Exception:
            pass
    for _ in range(4):
        prompt = (
            "Invent ONE brand-new viral Zack D. Films style 3D human body medical What-If topic. "
            "Pick one category randomly: Extreme Medical What-If, Hidden Organ Survival Mechanism, "
            "Everyday Habit Internal Damage, or Split-Second Trauma/Neuro Event. "
            f"{seed_hint}NEVER repeat or resemble: [{forbid}]. "
            "Return JSON ONLY with keys: topic (concise gripping medical scenario), "
            "category (one of the 4 categories), target_organ (exact primary organ/system)."
        )
        try:
            res = ollama_chat(prompt)
            topic = str(res.get("topic", "")).strip()
            if topic and not is_duplicate(topic, history):
                return {
                    "topic": topic,
                    "category": str(res.get("category", "Extreme Medical What-If")).strip(),
                    "target_organ": str(res.get("target_organ", "human body")).strip()
                }
        except Exception:
            time.sleep(2)
    raise RuntimeError("Stage 1 failed to invent a unique topic")

def normalize_prompts(vps):
    int_re = re.compile(r"(organ|heart|lung|brain|stomach|liver|kidney|vessel|artery|vein|nerve|cell|blood|muscle|bone|tissue|anatomy|inside|internal|cutaway|microscop|esophagus|trachea|gut|intestine|spine|skull|rib|eye|ear|tooth|membrane)", re.I)
    out = []
    for item in (vps if isinstance(vps, list) else []):
        s = re.sub(r"\s+", " ", str(item)).strip()
        if not s:
            continue
        if not s.startswith("[EXT]") and not s.startswith("[INT]"):
            tag = "[INT]" if int_re.search(s) else "[EXT]"
            s = f"{tag} {s}"
        out.append(s)
    if not out:
        out = ["[EXT] 3D male character standing under dramatic spotlight looking shocked"]
    while len(out) < 12:
        out.append(out[-1])
    return out[:12]

def stage1_script():
    sh(["bash", "-c", "dpkg --configure -a || true; DEBIAN_FRONTEND=noninteractive apt-get update -qq && DEBIAN_FRONTEND=noninteractive apt-get install -y -qq zstd ffmpeg libsndfile1 fonts-dejavu-core curl"])
    if not shutil.which("ollama"):
        sh(["bash", "-c", "curl -fsSL https://ollama.com/install.sh | sh"])
    if not ollama_ready(timeout=4):
        subprocess.Popen(["ollama", "serve"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        if not ollama_ready(timeout=60):
            raise RuntimeError("Ollama server failed to start")
    sh(["ollama", "pull", "qwen2.5:14b"])
    history = load_history()
    t_info = invent_topic(history)
    topic, organ = t_info["topic"], t_info["target_organ"]
    best = None
    for attempt in range(5):
        ka = "0" if attempt == 4 else "3m"
        prompt = (
            f"Write a viral 28-35 second Zack D. Films style 3D medical Shorts script about: '{topic}' (Organ: {organ}). "
            "Rules:\n"
            "1. WORD COUNT: Strictly 75 to 96 English words total (spoken narration ONLY, zero stage directions or speaker labels).\n"
            "2. 0-1.5s SHOCK HOOK: Direct 2nd-person visceral hook ('If you...', 'Right now inside your...', 'Never do this...') creating instant dread/curiosity.\n"
            "3. 4-BEAT RETENTION: Micro-cliffhanger escalation every ~5s using sensory visceral words (ripping, flooding, locking, crushing, burning, snapping).\n"
            "4. LOOP ENDING: End with a sharp cause->effect twist connecting cleanly back to the opening hook.\n"
            "5. VISUALS: Exactly 12 sequential 3D visual prompts in 'visual_prompts'. Each MUST begin with [EXT] (3D young adult character action) or [INT] (3D transparent skin cutaway/microscopic medical CGI of the organ). "
            "Beats 1-2=[EXT]/[INT] hook, Beats 3-9=escalating [INT]/[EXT], Beats 10-12=climax [INT] + aftermath.\n"
            "6. TITLE: Punchy max 60 chars, NO '#Shorts', NO clickbait emojis.\n"
            "7. HOOK_BANNER: 2 to 4 UPPERCASE words for 1.8s top flash.\n"
            "8. QUESTION: 1 short intriguing comment-bait question related to human biology.\n"
            "9. TAGS: list of 6 concise lowercase tags.\n"
            "Return JSON ONLY with keys: title, hook_banner, script, visual_prompts, question, tags."
        )
        try:
            res = ollama_chat(prompt, keep_alive=ka)
            script = re.sub(r"\[[^\]]+\]", "", str(res.get("script", "")))
            script = re.sub(r"^(Narrator|Host|Voiceover)\s*:\s*", "", script, flags=re.I)
            script = re.sub(r"\s+", " ", script).strip()
            wc = len(script.split())
            vps = normalize_prompts(res.get("visual_prompts"))
            title = re.sub(r"#shorts\b", "", str(res.get("title", topic)), flags=re.I).strip()[:75]
            hb = re.sub(r"[^A-Za-z0-9 ?!'-]", "", str(res.get("hook_banner", "WHAT HAPPENS INSIDE"))).upper().strip()[:32]
            q = str(res.get("question", "Have you ever felt this happen?")).strip()
            tags = [str(x).strip().lower() for x in res.get("tags", ["anatomy", "humanbody", "3danimation", "science", "medical"]) if str(x).strip()][:8]
            cand = {"topic": topic, "category": t_info["category"], "title": title, "hook_banner": hb or "INSIDE YOUR BODY", "script": script, "visual_prompts": vps, "question": q, "tags": tags}
            best = cand
            if 72 <= wc <= 105:
                break
        except Exception as e:
            print("Stage 1 retry err:", e)
            time.sleep(2)
    stop_ollama()
    if not best or len(best["script"].split()) < 45:
        raise RuntimeError("Stage 1 produced invalid script")
    json.dump(best, open("/tmp/script.json", "w", encoding="utf-8"), indent=2)
    return best

def setup_chatterbox_env():
    py = "/tmp/cb_venv/bin/python"
    if os.path.exists(py):
        return py
    if not shutil.which("uv"):
        sh([sys.executable, "-m", "pip", "install", "-q", "uv"])
    uv = shutil.which("uv") or "/root/.local/bin/uv"
    sh([uv, "venv", "/tmp/cb_venv", "--python", "3.11"])
    cons = "/tmp/cb_constraints.txt"
    open(cons, "w").write("numpy>=1.24.0,<2.0.0\nsetuptools<81\n")
    sh([uv, "pip", "install", "--python", py, "setuptools<81", "wheel", "numpy>=1.24.0,<2.0.0", "soundfile"])
    sh([uv, "pip", "install", "--python", py, "--no-build-isolation", "-c", cons, "spacy-pkuseg"])
    sh([uv, "pip", "install", "--python", py, "-c", cons, "chatterbox-tts", "soundfile"])
    return py

def stage2_tts(s):
    py = setup_chatterbox_env()
    tts_runner = "/tmp/run_cb.py"
    code = (
        "import json, os, re, numpy as np, soundfile as sf, torch\n"
        "os.environ['HF_HOME']='/tmp/hf_cache'\n"
        "os.environ['HF_HUB_CACHE']='/tmp/hf_cache/hub'\n"
        "from chatterbox.tts import ChatterboxTTS\n"
        "s = json.load(open('/tmp/script.json'))\n"
        "raw = re.split(r'(?<=[.!?])\\s+', s['script'].strip())\n"
        "sents = [x.strip() for x in raw if len(x.strip()) > 2]\n"
        "if not sents: sents = [s['script']]\n"
        "dev = 'cuda' if torch.cuda.is_available() else 'cpu'\n"
        "m = ChatterboxTTS.from_pretrained(device=dev)\n"
        "sr = int(m.sr)\n"
        "gap = np.zeros(int(sr * 0.05), dtype=np.float32)\n"
        "parts, chunks, cur = [], [], 0.0\n"
        "for txt in sents:\n"
        "    w = m.generate(txt, exaggeration=0.68, cfg_weight=0.45)\n"
        "    arr = w.squeeze().detach().cpu().numpy().astype(np.float32)\n"
        "    nz = np.where(np.abs(arr) > 0.008)[0]\n"
        "    if len(nz) > 0: arr = arr[max(0, nz[0]-int(sr*0.02)):min(len(arr), nz[-1]+int(sr*0.04))]\n"
        "    dur = len(arr) / sr\n"
        "    parts.append(arr); parts.append(gap)\n"
        "    chunks.append({'text': txt, 'start': round(cur, 3), 'end': round(cur + dur, 3)})\n"
        "    cur += dur + 0.05\n"
        "full = np.concatenate(parts) if parts else np.zeros(sr * 25, dtype=np.float32)\n"
        "mx = float(np.max(np.abs(full))) if len(full) else 1.0\n"
        "if mx > 0.001: full = full / mx * 0.92\n"
        "sf.write('/tmp/voice.wav', full, sr)\n"
        "meta = {'wav': '/tmp/voice.wav', 'sr': sr, 'duration': round(len(full)/sr, 3), 'chunks': chunks}\n"
        "json.dump(meta, open('/tmp/audio_meta.json', 'w'), indent=2)\n"
        "print('TTS OK:', meta['duration'], 'chunks:', len(chunks))\n"
    )
    open(tts_runner, "w", encoding="utf-8").write(code)
    sh([py, tts_runner])
    return json.load(open("/tmp/audio_meta.json", "r", encoding="utf-8"))

def save_upload_meta(s, m):
    hist = load_history()
    ep = len(hist) + 1
    meta = {
        "episode": ep,
        "topic": s["topic"],
        "category": s["category"],
        "title": s["title"],
        "question": s["question"],
        "tags": s["tags"],
        "script": s["script"],
        "duration": m["duration"]
    }
    json.dump(meta, open("/kaggle/working/upload_meta.json", "w", encoding="utf-8"), indent=2)

if __name__ == "__main__":
    s = stage1_script()
    m = stage2_tts(s)
    save_upload_meta(s, m)
    from render_stage34 import stage3_render, stage4_assemble
    stage3_render(s, m)
    stage4_assemble(s, m)
    print("ALL 4 STAGES COMPLETE!")
