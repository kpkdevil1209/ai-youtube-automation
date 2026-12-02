import os, re, gc, glob, json, time, shutil, random, subprocess, urllib.request

OUT, REPO = "/kaggle/working", "kpkdevil1209/ai-youtube-automation"
LEAK_RE = re.compile(r"(under\s*\d+\s*chars?|characters?|file\s*#?\d*|icy\s*cola|and\s+that\s+is\s+why|#shorts?|title:)", re.I)
SPK_RE = re.compile(r"(?im)(?:^\s*[mf]\s*:|(?:^|\s)(?:[smf]\d+|speaker\s*\d*|narrator|host|voiceover|vo)\s*:)\s*|\[[^\]]*\]|\([^)]*\)|[*_#]")
VAGUE_RE = re.compile(r"^(?:you'?re in|imagine|picture this|in (?:19|20)\d\d|scientists|researchers|did you know|have you ever)", re.I)
BAD_T_RE = re.compile(r"(scientists|researchers|new study|breakthrough|you won'?t believe|top \d+|secret trick|life hack)", re.I)
GOOD_T_RE = re.compile(r"^(?:what happens|what if|why |how |the \d{4} )", re.I)
PHYS_RE = re.compile(r"\b(push|pull|tear|puls|swell|crush|burst|flow|vibrat|snap|flood|collaps|squeez|expand|glow|crack|rip|pump|tighten|shak)\w*\b", re.I)
STOP = {"what", "happens", "inside", "your", "body", "with", "when", "that", "this", "from", "into", "they", "would", "could", "have", "during", "while"}
CATS = [
    ("EVERYDAY_BODY_PANIC", "Everyday dangerous habit or bodily accident (e.g. holding a violent sneeze, popping a danger-triangle pimple, sleeping with loud earbuds, inhaling sparkling water)"),
    ("EXTREME_HYPOTHETICAL", "Extreme 'What If' anatomical or physics twist on the human body (e.g. hummingbird heart at 1200 BPM, doubling gravity for 10 seconds, zero-sound anechoic dark room)"),
    ("SURVIVAL_MECHANICS", "Surprising physics/engineering survival mechanism (e.g. airplane window pinhole pressure, trapped in sinking car door pressure, rapid deep-sea ascent bubbles)"),
    ("FORENSIC_MYSTERY", "Real bizarre forensic, medical, or historical survival case naming the exact incident (e.g. Otzi the Iceman, Phineas Gage iron rod, 1986 balloon disaster, 1962 trapped miner)"),
]

def sh(c, env=None, quiet=False):
    kw = {"shell": isinstance(c, str), "env": env, "check": True}
    if quiet: kw["stdout"] = kw["stderr"] = subprocess.DEVNULL
    return subprocess.run(c, **kw)

def dur_of(p):
    return float(subprocess.check_output(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "default=noprint_wrappers=1:nokey=1", p]).decode().strip())

def clean_txt(t):
    t = SPK_RE.sub(" ", str(t or ""))
    t = re.sub(r"^(?:in this video|did you know|have you ever wondered|today we)[,:\s]+", "", t, flags=re.I)
    t = re.sub(r"\band that is why\b", "which triggers", t, flags=re.I)
    return re.sub(r"\s+", " ", LEAK_RE.sub("", t)).strip()

def sig_words(s):
    return {w for w in re.findall(r"[a-z]{4,}", str(s).lower()) if w not in STOP}

def is_duplicate(cand, used_list):
    cw = sig_words(cand)
    return any(cand.lower() == u.lower() or len(cw & sig_words(u)) >= 2 for u in used_list)

def ollama_json(prompt, temp=0.7):
    body = json.dumps({"model": "qwen2.5:14b", "prompt": prompt, "stream": False, "format": "json", "options": {"temperature": temp}}).encode()
    raw = json.loads(urllib.request.urlopen(urllib.request.Request("http://127.0.0.1:11434/api/generate", data=body, headers={"Content-Type": "application/json"}), timeout=180).read())["response"]
    return json.loads(re.search(r"\{.*\}", raw, re.S).group(0))

def load_input_json(name):
    for p in glob.glob(f"/kaggle/input/**/{name}", recursive=True):
        try: return json.load(open(p, encoding="utf-8"))
        except Exception: pass
    return None

def invent_topic():
    ph = load_input_json("posted_history.json")
    used = [str(x.get("topic") if isinstance(x, dict) else x).strip() for x in (ph.get("topics", []) if isinstance(ph, dict) else (ph or [])) if x]
    cat, rule = random.choice(CATS)
    avoid = "; ".join(used[-35:]) or "none"
    tp_prompt = (
        f"Return JSON with key 'topic'. Category: {cat} ({rule}). "
        "Invent ONE fresh, ultra-viral Zack D Films / ANATOMATRIX YouTube Shorts topic (max 13 words). "
        "Rules: Must start with 'What happens', 'What if', 'Why', 'How', or a named real incident ('The 19xx ...'). "
        "Must name a concrete body part, object, or real event. NO vague clickbait, NO 'scientists discovered'. "
        f"DO NOT repeat or overlap with these already used topics: {avoid}."
    )
    best = ""
    for k in range(6):
        try:
            cand = clean_txt(ollama_json(tp_prompt, min(1.05, 0.88 + 0.03 * k)).get("topic", "")).rstrip(".")
            if 5 <= len(cand.split()) <= 16 and not BAD_T_RE.search(cand) and not is_duplicate(cand, used):
                best = cand
                if GOOD_T_RE.search(cand): print(f"Invented [{cat}]: {cand}"); return cat, cand
        except Exception as e: print(f"Topic gen err {k}: {e}")
    if best: print(f"Invented [{cat}]: {best}"); return cat, best
    raise RuntimeError("Topic generation failed")

def load_s34():
    urls = [f"https://raw.githubusercontent.com/{REPO}/main/kaggle_render/render_stage34.py?t={int(time.time())}", f"https://api.github.com/repos/{REPO}/contents/kaggle_render/render_stage34.py"]
    for u in urls:
        try:
            hdr = {"User-Agent": "Mozilla/5.0"}
            if "api.github" in u: hdr["Accept"] = "application/vnd.github.raw"
            txt = urllib.request.urlopen(urllib.request.Request(u, headers=hdr), timeout=25).read().decode("utf-8")
            if "def stage3_render" in txt:
                open("/tmp/render_stage34.py", "w", encoding="utf-8").write(txt)
                import importlib.util
                sp = importlib.util.spec_from_file_location("s34", "/tmp/render_stage34.py")
                mod = importlib.util.module_from_spec(sp); sp.loader.exec_module(mod)
                return mod.stage3_render, mod.stage4_assemble
        except Exception as e: print("S34 fetch err:", e)
    raise RuntimeError("Failed to fetch render_stage34.py")

def stage1_script():
    if not shutil.which("ollama"):
        sh("which zstd >/dev/null || (apt-get update -qq && apt-get install -y -qq zstd)", quiet=True)
        sh("curl -fsSL https://ollama.com/download/ollama-linux-amd64.tar.zst -o /tmp/olm.zst && zstd -d -c /tmp/olm.zst | tar -x -C /usr && rm -f /tmp/olm.zst")
    env = {**os.environ, "CUDA_VISIBLE_DEVICES": "0"}
    srv = subprocess.Popen(["ollama", "serve"], env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    for _ in range(30):
        try:
            if urllib.request.urlopen("http://127.0.0.1:11434/api/tags", timeout=2).status == 200: break
        except Exception: time.sleep(1)
    sh(["ollama", "pull", "qwen2.5:14b"], env=env, quiet=True)
    cat, topic = invent_topic()
    prompt = (
        f"Return JSON keys: topic, title, hook, description, pinned_comment, tags, script, visual_prompts. Category: {cat}. Topic: {topic}. "
        "Style: Zack D Films 3D medical/physics YouTube Short in 2nd-person ('you/your'). "
        "script: 82 to 95 words across 5 to 6 sentences, NO speaker labels, NO vague/poetic fluff, NO date teasers like 'You are in 2013'. "
        "Sentence 1 (first 3s): MUST open with a direct 'What happens' / 'What if' question or concrete fact naming the exact mechanism. "
        "Sentences 2-5: explain ONLY that single mechanism step-by-step inside the body (mention exact organs: heart, blood cells, veins, lungs, stomach, brain, eardrum, or bones). "
        "Last sentence: shocking consequence ending with a grammatical loop-bridge phrase (like 'right before the pressure') flowing smoothly back into Sentence 1. "
        "hook: 3-5 uppercase words. title: clean punchy line under 52 chars, NO #Shorts. "
        "description: 1 short intriguing sentence, no hashtags. pinned_comment: 1 curiosity question. tags: 5 lowercase strings. "
        "visual_prompts: 12 concrete 3D medical prompts showing ONLY the exact organ or adult human reaction being narrated."
    )
    best = None
    for k in range(4):
        try: cand = ollama_json(prompt, 0.65)
        except Exception as e: print(f"S1 err {k}: {e}"); continue
        scr = clean_txt(cand.get("script", ""))
        if VAGUE_RE.search(scr): print(f"S1 vague skip {k}: {scr[:45]}"); continue
        cand["script"] = scr
        vp = [clean_txt(x.get("prompt") or x.get("description") or x if isinstance(x, dict) else x) for x in (cand.get("visual_prompts") or []) if x]
        cand["visual_prompts"] = [x if PHYS_RE.search(x) else f"camera pushes forward as {x}, causing tissues and blood cells to pulse under rising pressure" for x in vp if x]
        wc = len(scr.split())
        print(f"S1 try {k}: wc={wc} vp={len(cand['visual_prompts'])}")
        if wc >= 55 and len(cand["visual_prompts"]) >= 4:
            best = cand
            if 78 <= wc <= 98 and len(cand["visual_prompts"]) >= 10: break
    if not best: raise RuntimeError("Stage 1 failed")
    if len(best["script"].split()) < 76:
        best["script"] += " Inside your chest, rising internal pressure squeezes blood cells through tiny veins until your heart spikes, triggering the exact moment where this cycle begins."
    wds = best["script"].split()
    if len(wds) > 96:
        cut = " ".join(wds[:96]); p = cut.rfind(".")
        best["script"] = cut[:p + 1] if p > 220 else cut.rstrip(".") + "."
    vp, angs = best["visual_prompts"][:12], ["medium close-up showing ", "translucent anatomical cutaway showing ", "macro medical view capturing ", "tense adult reaction as "]
    while len(vp) < 12: vp.append(angs[len(vp) % 4] + vp[len(vp) % len(vp)])
    best["visual_prompts"] = vp; best["category"] = cat
    best["topic"] = clean_txt(best.get("topic") or topic)[:80]
    best["title"] = re.sub(r"[#]+", "", clean_txt(best.get("title") or topic)).strip()[:55] or topic[:55]
    best["description"] = clean_txt(best.get("description") or topic)[:180] or topic
    best["pinned_comment"] = clean_txt(best.get("pinned_comment") or "Notice how the ending loops straight into the first second?")[:140]
    best["hook"] = best["hook_banner"] = re.sub(r"[{}\r\n:]", "", clean_txt(best.get("hook") or "WAIT FOR THE END").upper())[:36]
    best["lines"] = [s.strip() for s in re.split(r"(?<=[.!?])\s+", best["script"]) if s.strip()]
    best["tags"] = best.get("tags") if isinstance(best.get("tags"), list) and best["tags"] else ["shorts", "science", "anatomy", "facts", "3d"]
    srv.terminate(); srv.wait(); shutil.rmtree("/root/.ollama", ignore_errors=True)
    open(f"{OUT}/current_script.json", "w", encoding="utf-8").write(json.dumps(best, indent=2))
    return best

def stage2_audio(sc):
    uv = shutil.which("uv") or "/root/.local/bin/uv"
    if not os.path.exists(uv): sh("curl -LsSf https://astral.sh/uv/install.sh | sh", quiet=True)
    ve, py = "/tmp/cb_venv", "/tmp/cb_venv/bin/python"
    if not os.path.exists(py):
        sh([uv, "venv", ve, "--python", "3.11"], quiet=True)
        sh([uv, "pip", "install", "--python", py, "numpy>=1.24.0,<2.0.0", "setuptools<82", "wheel"], quiet=True)
        sh([uv, "pip", "install", "--python", py, "--index-url", "https://download.pytorch.org/whl/cu124", "torch==2.6.0", "torchaudio==2.6.0"], quiet=True)
        try: sh([uv, "pip", "install", "--python", py, "--no-build-isolation", "chatterbox-tts", "soundfile", "edge-tts"], quiet=True)
        except Exception:
            sh([uv, "pip", "install", "--python", py, "--no-deps", "chatterbox-tts"], quiet=True)
            sh([uv, "pip", "install", "--python", py, "transformers==4.46.3", "diffusers==0.29.0", "conformer==0.3.2", "s3tokenizer", "librosa==0.11.0", "pyloudnorm", "resemble-perth", "omegaconf", "einops", "safetensors", "huggingface_hub", "soundfile", "scipy", "edge-tts"], quiet=True)
    cb_lines = [
        "import os, re, sys, json, types, subprocess, numpy as np, soundfile as sf",
        "os.environ['TRANSFORMERS_ATTN_IMPLEMENTATION'] = 'eager'",
        "for n in ('spacy_pkuseg', 'gradio'):",
        "    if n not in sys.modules: m = types.ModuleType(n); m.pkuseg = lambda *a, **k: None; sys.modules[n] = m",
        "txt = open('/tmp/tts_txt.txt').read().strip()",
        "sents = [s.strip() for s in re.split(r'(?<=[.!?])\\s+', txt) if s.strip()]",
        "chunks, cur = [], ''",
        "for s in sents:",
        "    if not cur or len(cur) < 55 or len(cur) + len(s) < 220: cur = (cur + ' ' + s).strip()",
        "    else: chunks.append(cur); cur = s",
        "if cur: chunks.append(cur)",
        "durs = []",
        "try:",
        "    import perth",
        "    if getattr(perth, 'PerthImplicitWatermarker', None) is None:",
        "        class _P:\n            def apply_watermark(self, w, **k): return w",
        "        perth.PerthImplicitWatermarker = _P",
        "    from chatterbox.tts import ChatterboxTTS",
        "    m = ChatterboxTTS.from_pretrained('cuda'); parts = []",
        "    for i, c in enumerate(chunks):",
        "        w = m.generate(c, exaggeration=0.52, cfg_weight=0.45).squeeze().cpu().numpy(); parts.append(w)",
        "        p = 0.05 if i < len(chunks) - 1 else 0.0",
        "        if p: parts.append(np.zeros(int(m.sr * p), dtype=np.float32))",
        "        durs.append(len(w) / m.sr + p)",
        "    sf.write('/tmp/voice_raw.wav', np.concatenate(parts), m.sr)",
        "except Exception as e:",
        "    print('CB fallback:', e); durs = []",
        "    subprocess.run([sys.executable, '-m', 'edge_tts', '--voice', 'en-US-AndrewMultilingualNeural', '--rate=+6%', '--text', txt, '--write-media', '/tmp/v.mp3'], check=True)",
        "    subprocess.run(['ffmpeg', '-y', '-i', '/tmp/v.mp3', '/tmp/voice_raw.wav'], check=True)",
        "json.dump({'chunks': chunks, 'durs': durs}, open('/tmp/cb_meta.json', 'w'))",
    ]
    open("/tmp/tts_txt.txt", "w").write(sc["script"]); open("/tmp/cb_run.py", "w").write("\n".join(cb_lines)); sh([py, "/tmp/cb_run.py"])
    sh(["ffmpeg", "-y", "-i", "/tmp/voice_raw.wav", "-af", "silenceremove=start_periods=1:start_threshold=-40dB,areverse,silenceremove=start_periods=1:start_threshold=-40dB,areverse", "/tmp/voice_trim.wav"], quiet=True)
    raw = dur_of("/tmp/voice_trim.wav"); tgt = max(29.0, min(41.5, raw)); spd = max(0.92, min(1.18, raw / tgt))
    sh(["ffmpeg", "-y", "-i", "/tmp/voice_trim.wav", "-af", f"atempo={spd:.4f},apad=pad_dur=0.10", "/tmp/voice.wav"], quiet=True)
    dur = dur_of("/tmp/voice.wav"); sp_dur = max(1.0, dur - 0.10); print(f"Audio: raw={raw:.2f}s speech={sp_dur:.2f}s final={dur:.2f}s")
    cm = json.load(open("/tmp/cb_meta.json")); chunks, durs = cm["chunks"], cm["durs"]; beats = []
    if durs and len(durs) == len(chunks) and sum(durs) > 0:
        cur_t, k = 0.0, sp_dur / sum(durs)
        for ch, cd in zip(chunks, durs):
            cd_s = cd * k; cw = ch.split()
            for i in range(0, len(cw), 2):
                beats.append({"w": " ".join(cw[i:i+2]), "t": round(cur_t + cd_s * i / max(1, len(cw)), 3), "e": round(cur_t + cd_s * min(len(cw), i + 2) / max(1, len(cw)), 3)})
            cur_t += cd_s
    else:
        wds = sc["script"].split()
        for i in range(0, len(wds), 2):
            beats.append({"w": " ".join(wds[i:i+2]), "t": round(sp_dur * i / max(1, len(wds)), 3), "e": round(sp_dur * min(len(wds), i + 2) / max(1, len(wds)), 3)})
    cuts = [round(dur * i / 12.0, 3) for i in range(13)]
    shutil.rmtree(ve, ignore_errors=True); gc.collect()
    return {"dur": dur, "cuts": cuts, "beats": beats}

if __name__ == "__main__":
    sh(["nvidia-smi", "-L"]); s3, s4 = load_s34(); s = stage1_script(); m = stage2_audio(s); s3(s, m); s4(s, m)
