import os, re, gc, glob, json, time, shutil, random, subprocess, urllib.request

OUT, REPO = "/kaggle/working", "kpkdevil1209/ai-youtube-automation"
LEAK_RE = re.compile(r"(under\s*\d+\s*chars?|characters?|file\s*#?\d*|icy\s*cola|and\s+that\s+is\s+why|#shorts?|title:)", re.I)
SPK_RE = re.compile(r"(?im)(?:^\s*[mf]\s*:|(?:^|\s)(?:[smf]\d+|speaker\s*\d*|narrator|host|voiceover|vo)\s*:)\s*|\[[^\]]*\]|\([^)]*\)|[*_#]")
PHYS_RE = re.compile(r"\b(push|pull|tear|puls|swell|crush|burst|flow|vibrat|snap|flood|collaps|squeez|expand|glow|crack|rip|pump|tighten|shak)\w*\b", re.I)
TOPICS = [
    ("EXTREME_HYPOTHETICAL", "What happens inside your body if you swallow tiny neodymium magnets"),
    ("EXTREME_HYPOTHETICAL", "What happens to your brain inside a zero-sound dark room"),
    ("EXTREME_HYPOTHETICAL", "What if humans had a hummingbird heart beating 1200 times a minute"),
    ("EXTREME_HYPOTHETICAL", "What happens to your body if gravity suddenly doubles for ten seconds"),
    ("EVERYDAY_DANGER", "What happens inside your head if you hold in a violent sneeze"),
    ("EVERYDAY_DANGER", "What happens to your eardrums and skull when sleeping with loud earbuds"),
    ("EVERYDAY_DANGER", "Why airplane windows have a tiny pinhole that keeps the cabin alive"),
    ("EVERYDAY_DANGER", "What happens to your spine when you violently crack your own neck"),
    ("FORENSIC_CASE", "What actually killed Otzi the Iceman in the frozen Alps mystery"),
    ("FORENSIC_CASE", "The 1986 balloon disaster that secretly paralyzed an entire city"),
    ("FORENSIC_CASE", "The weird 1962 breathing trick that kept a trapped miner alive"),
    ("FORENSIC_CASE", "How one tiny screw mistake locked a giant bank vault forever"),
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

def load_input_json(name):
    for p in glob.glob(f"/kaggle/input/**/{name}", recursive=True):
        try: return json.load(open(p, encoding="utf-8"))
        except Exception: pass
    return None

def pick_topic():
    ph = load_input_json("posted_history.json")
    used = {str(x.get("topic") if isinstance(x, dict) else x).lower() for x in (ph.get("topics", []) if isinstance(ph, dict) else (ph or []))}
    tr = load_input_json("trending_topic.json")
    if isinstance(tr, dict) and tr.get("topic") and str(tr["topic"]).lower() not in used and len(str(tr["topic"])) > 14:
        return str(tr.get("category") or "VIRAL"), str(tr["topic"]).strip()
    fresh = [t for t in TOPICS if t[1].lower() not in used]
    return random.choice(fresh or TOPICS)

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
    cat, topic = pick_topic()
    prompt = (
        f"Return JSON keys: topic, title, hook, description, pinned_comment, tags, script, visual_prompts. Category: {cat}. Topic: {topic}. "
        "Style: Zack D Films 3D medical/physics YouTube Short in 2nd-person ('you/your'). "
        "script: 80 to 92 words across 5 to 6 sentences, NO speaker labels (no S1:, Narrator:), NO 'Did you know'. "
        "Act 1 (Sentence 1): 0-second in-media-res hook starting directly in action. "
        "Act 2 (Sentences 2-4): step-by-step internal anatomical/physical failure mentioning exact organs/cells (e.g. heart, blood cells, veins, neurons, lungs, eardrum). "
        "Act 3 (Last sentence): brutal consequence ending cleanly with a loop-bridge phrase (like 'right before the pressure') flowing back into Sentence 1. "
        "hook: 3-5 uppercase words. title: clean punchy line under 52 chars, NO #Shorts or hashtags. "
        "description: 1 short hook sentence, no hashtags. pinned_comment: 1 curiosity question. tags: 5 lowercase strings. "
        "visual_prompts: 12 3D prompts using 'Action Verb + Physical Consequence' (alternate exterior emotion shots and internal X-ray organ/cell cutaways)."
    )
    best = None
    for k in range(3):
        body = json.dumps({"model": "qwen2.5:14b", "prompt": prompt, "stream": False, "format": "json", "options": {"temperature": 0.72}}).encode()
        try:
            raw = json.loads(urllib.request.urlopen(urllib.request.Request("http://127.0.0.1:11434/api/generate", data=body, headers={"Content-Type": "application/json"}), timeout=180).read())["response"]
            cand = json.loads(re.search(r"\{.*\}", raw, re.S).group(0))
        except Exception as e: print(f"S1 err {k}: {e}"); continue
        cand["script"] = clean_txt(cand.get("script", ""))
        vp = [clean_txt(x.get("prompt") or x.get("description") or x if isinstance(x, dict) else x) for x in (cand.get("visual_prompts") or []) if x]
        cand["visual_prompts"] = [x if PHYS_RE.search(x) else f"camera pushes forward as {x}, causing tissues and blood cells to pulse under rising pressure" for x in vp if x]
        wc = len(cand["script"].split())
        print(f"S1 try {k}: wc={wc} vp={len(cand['visual_prompts'])}")
        if wc >= 55 and len(cand["visual_prompts"]) >= 4:
            best = cand
            if 75 <= wc <= 96 and len(cand["visual_prompts"]) >= 10: break
    if not best: raise RuntimeError("Stage 1 failed")
    if len(best["script"].split()) < 74:
        best["script"] += " Inside your chest, rising internal pressure squeezes blood cells through tiny veins until your heart spikes, triggering the exact moment where this cycle begins."
    wds = best["script"].split()
    if len(wds) > 95:
        cut = " ".join(wds[:95]); p = cut.rfind(".")
        best["script"] = cut[:p + 1] if p > 220 else cut.rstrip(".") + "."
    vp, angs = best["visual_prompts"][:12], ["extreme close-up pushing in while ", "translucent X-ray cutaway showing ", "low-angle shaking shot as ", "macro zoom capturing "]
    while len(vp) < 12: vp.append(angs[len(vp) % 4] + vp[len(vp) % len(vp)])
    best["visual_prompts"] = vp; best["category"] = cat
    best["topic"] = clean_txt(best.get("topic") or topic)[:80]
    best["title"] = re.sub(r"[#]+", "", clean_txt(best.get("title") or topic)).strip()[:55] or topic[:55]
    best["description"] = clean_txt(best.get("description") or topic)[:180] or topic
    best["pinned_comment"] = clean_txt(best.get("pinned_comment") or "Did you notice how the ending loops straight back to the first second?")[:140]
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
        "        p = 0.06 if i < len(chunks) - 1 else 0.0",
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
    sh(["ffmpeg", "-y", "-i", "/tmp/voice_raw.wav", "-af", "silenceremove=start_periods=1:start_threshold=-42dB,areverse,silenceremove=start_periods=1:start_threshold=-42dB,areverse", "/tmp/voice_trim.wav"], quiet=True)
    raw = dur_of("/tmp/voice_trim.wav"); tgt = max(32.5, min(41.0, raw)); spd = max(0.90, min(1.22, raw / tgt))
    sh(["ffmpeg", "-y", "-i", "/tmp/voice_trim.wav", "-af", f"atempo={spd:.4f},apad=whole_dur={tgt:.3f}", "/tmp/voice.wav"], quiet=True)
    dur, sp_dur = dur_of("/tmp/voice.wav"), raw / spd; print(f"Audio: raw={raw:.2f}s spd={sp_dur:.2f}s final={dur:.2f}s")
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
