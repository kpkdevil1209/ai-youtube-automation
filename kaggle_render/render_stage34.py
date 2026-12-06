import os, re, gc, glob, shutil, subprocess, torch
from diffusers import StableDiffusionPipeline, AnimateDiffPipeline, MotionAdapter, EulerDiscreteScheduler
from diffusers.utils import export_to_video
from transformers import CLIPVisionModelWithProjection
from huggingface_hub import hf_hub_download
from safetensors.torch import load_file

BASE = "emilianJR/epiCRealism"
STYLE = "Realistic 3D medical animation, translucent human anatomy, clean studio lighting, no cartoon monsters or deformed limbs"
NEG = "child, kid, baby, boy, detached legs, monster, smile, laughing, deformed limbs, changing hair, cartoon, 2d, text, watermark, blurry"
CHAR = "30-year-old bald adult man in gray crewneck t-shirt, realistic 3D medical animation character, neutral studio lighting, centered single subject, solo"
SCALES = [
    "extreme dramatic shock close-up face, intense studio rim light",
    "macro translucent X-ray cross-section cutaway",
    "tight over-the-shoulder panic reaction shot",
    "microscopic cellular level close-up view",
    "translucent full organ X-ray cutaway",
    "low angle tilted high-tension portrait",
    "deep internal anatomical macro zoom",
    "tight side-profile sweating distress shot",
    "extreme dramatic X-ray shock climax view",
    "microscopic tissue damage reaction close-up",
    "translucent upper-body system reaction shot",
    "front medium tension shot matching opening frame",
]
ORGANS = [
    (r"pimple|acne|bacteria|pus|triangle|sinus|nose", "macro 3D medical cutaway of facial danger triangle skin showing bacteria entering valveless facial veins toward skull base"),
    (r"blood|cell|vein|arter|vessel|clot|caffeine|energy|sugar", "microscopic 3D medical animation inside glowing human blood vessel, red blood cells and adrenaline molecules surging rapidly"),
    (r"heart|beat|pulse|pump|chest|cardiac|pressure", "translucent human chest X-ray cutaway showing realistic 3D beating heart muscle slamming violently inside ribcage"),
    (r"brain|neuron|nerve|synap|skull|mind|hallucinat|head", "translucent human skull cutaway showing glowing 3D brain cortex with intense electric neuron sparks and swelling vessels"),
    (r"ear|hear|sound|ring|drum|silent|ech|quiet|sneeze|throat", "macro 3D medical cutaway inside human head and ear canal showing extreme air pressure stretching the eardrum"),
    (r"stomach|acid|gut|digest|nausea|swallow|gum|magnet", "translucent abdomen cutaway showing glowing 3D stomach acid churning and intestinal walls pulling under tension"),
    (r"lung|breath|air|oxygen|chok|suffocat|diaphragm", "translucent torso X-ray cutaway showing twin 3D lungs expanding under extreme pressure inside ribcage"),
    (r"bone|joint|shoulder|knee|neck|spine|crack|dislocat|fractur|rib", "translucent 3D skeletal cutaway showing vertebrae bones, arteries, and joint ligaments snapping under pressure"),
    (r"eye|pupil|retina|vision|blind|blink|lens|sleep", "macro 3D medical cutaway inside human eyeball showing inflamed cornea and optic nerve glowing rapidly"),
    (r"skin|sweat|pore|burn|cold|freez|frost|wet|hair", "microscopic 3D cutaway of human skin layers showing pores, sweat glands, and nerve endings pulsing rapidly"),
]

def _mood(t):
    s = t.lower()
    if any(k in s for k in ("panic", "terrify", "kill", "die", "stop", "fail", "burst", "ruptur", "explod", "fatal")):
        return "panicked wide-eyed terrified face, sweating forehead, open gasp"
    if any(k in s for k in ("pain", "ache", "burn", "tear", "snap", "crack", "hurt", "cramp", "pressure", "swell")):
        return "painful grimacing face, clenched jaw, sweating temples, tense neck"
    if any(k in s for k in ("shock", "sudden", "weird", "strange", "dizzy", "ring", "spiral", "worst")):
        return "shocked frowning face, raised eyebrows, tense worried stare"
    if any(k in s for k in ("collapse", "weak", "fade", "tired", "pale", "slow", "numb")):
        return "exhausted pale face, drooping eyelids, strained breathing"
    return "serious tense alert face, focused wide eyes"

def _p(sp, vp, i, force_int=False):
    comb = f"{sp} {vp}"
    org = next((v for pat, v in ORGANS if re.search(pat, comb.lower())), "")
    sc = SCALES[i % len(SCALES)]
    if force_int or (org and i % 2 == 1) or i in (3, 6, 9):
        v = org or f"translucent human body X-ray cutaway showing internal glowing organs reacting to {vp[:60]}"
        return f"{sc}, {v}, {STYLE}", True
    act = re.sub(r"[^a-zA-Z0-9 ,.-]", "", vp or sp)[:75]
    return f"{CHAR}, {_mood(comb)}, {sc}, {act}, {STYLE}", False

def _clr():
    gc.collect()
    if torch.cuda.is_available(): torch.cuda.empty_cache()

def _opt(p):
    if hasattr(p, "enable_vae_slicing"): p.enable_vae_slicing()
    elif hasattr(getattr(p, "vae", None), "enable_slicing"): p.vae.enable_slicing()
    if hasattr(p, "enable_vae_tiling"): p.enable_vae_tiling()
    elif hasattr(getattr(p, "vae", None), "enable_tiling"): p.vae.enable_tiling()

def stage3_render(s, m=None, *args, **kwargs):
    os.makedirs("/tmp/clips", exist_ok=True)
    sd = s if isinstance(s, dict) else {"visual_prompts": s}
    md = m if isinstance(m, dict) else {}
    vps = list(sd.get("visual_prompts") or sd.get("prompts") or sd.get("beats") or [])[:12]
    sc_raw = sd.get("script", "")
    words = re.sub(r"\b(S\d+|Narrator|[MF]):", "", " ".join(sc_raw) if isinstance(sc_raw, list) else str(sc_raw)).split()
    step = max(1, len(words) // 12)
    while len(vps) < 12: vps.append(vps[-1] if vps else "human body reacting internally")
    hs = set(sd.get("hero_shots") or sd.get("hs") or md.get("hs") or [1, 4, 8])
    prms = [_p(" ".join(words[i * step:(i + 1) * step]), str(vps[i]), i, i in hs) for i in range(12)]
    clips = [f"/tmp/clips/c{i}.mp4" for i in range(12)]

    sp = StableDiffusionPipeline.from_pretrained(BASE, torch_dtype=torch.float16, safety_checker=None, requires_safety_checker=False).to("cuda")
    ref = sp(f"{CHAR}, front portrait, neutral face, {STYLE}", negative_prompt=NEG, width=512, height=512, num_inference_steps=20, generator=torch.Generator("cuda").manual_seed(42)).images[0]
    ref.save("/tmp/char_ref.png"); del sp; _clr()

    wp = None
    try:
        from diffusers import WanPipeline, AutoencoderKLWan
        w_vae = AutoencoderKLWan.from_pretrained("Wan-AI/Wan2.1-T2V-1.3B-Diffusers", subfolder="vae", torch_dtype=torch.float32)
        wp = WanPipeline.from_pretrained("Wan-AI/Wan2.1-T2V-1.3B-Diffusers", vae=w_vae, torch_dtype=torch.float16)
        _opt(wp); wp.enable_model_cpu_offload()
        for i in sorted(hs):
            if i < 12 and prms[i][1]:
                fr = wp(prompt=prms[i][0], negative_prompt=NEG, height=480, width=480, num_frames=25, num_inference_steps=12, guidance_scale=5.0).frames[0]
                export_to_video(fr, clips[i], fps=12)
    except Exception as e:
        print("Wan fallback:", e)
    finally:
        if wp is not None: del wp
        _clr()

    enc = CLIPVisionModelWithProjection.from_pretrained("h94/IP-Adapter", subfolder="models/image_encoder", torch_dtype=torch.float16)
    ad = MotionAdapter()
    ad.load_state_dict(load_file(hf_hub_download("ByteDance/AnimateDiff-Lightning", "animatediff_lightning_8step_diffusers.safetensors"), device="cpu"))
    ad = ad.to(torch.float16)
    pipe = AnimateDiffPipeline.from_pretrained(BASE, motion_adapter=ad, image_encoder=enc, torch_dtype=torch.float16).to("cuda")
    pipe.scheduler = EulerDiscreteScheduler.from_config(pipe.scheduler.config, timestep_spacing="trailing", beta_schedule="linear")
    if hasattr(pipe, "safety_checker"): pipe.safety_checker = None
    pipe.load_ip_adapter("h94/IP-Adapter", subfolder="models", weight_name="ip-adapter_sd15.safetensors")
    pipe = pipe.to("cuda"); _opt(pipe)
    for i in range(12):
        if os.path.exists(clips[i]) and os.path.getsize(clips[i]) > 1000: continue
        pipe.set_ip_adapter_scale(0.0 if prms[i][1] else 0.62)
        fr = pipe(prompt=prms[i][0], negative_prompt=NEG, ip_adapter_image=ref, num_frames=16, height=672, width=384, num_inference_steps=8, guidance_scale=1.5).frames[0]
        export_to_video(fr, clips[i], fps=8)
    del pipe, enc, ad; _clr()
    return clips

def _ts(x):
    return f"{int(x//3600)}:{int((x%3600)//60):02d}:{x%60:05.2f}"

def _ass(sd, md, D):
    hdr = "[Script Info]\nScriptType: v4.00+\nPlayResX: 1080\nPlayResY: 1920\n\n[V4+ Styles]\nFormat: Name,Fontname,Fontsize,PrimaryColour,OutlineColour,BackColour,Bold,Italic,Underline,StrikeOut,ScaleX,ScaleY,Spacing,Angle,BorderStyle,Outline,Shadow,Alignment,MarginL,MarginR,MarginV,Encoding\nStyle: Cap,DejaVu Sans,78,&H00FFFFFF,&H00000000,&H90000000,-1,0,0,0,100,100,0,0,1,6,3,2,50,50,290,1\nStyle: Hook,DejaVu Sans,68,&H0000FFFF,&H00000000,&HC0000000,-1,0,0,0,100,100,0,0,1,6,3,8,45,45,165,1\n\n[Events]\nFormat: Layer,Start,End,Style,Text\n"
    raw = md.get("chunks") if isinstance(md, dict) else None
    rows = []
    if raw:
        for c in raw:
            rows.append((float(c["start"]), float(c["end"]), str(c["text"]).strip()))
    else:
        sc = sd.get("script", "")
        w = re.sub(r"\b(S\d+|Narrator|[MF]):", "", " ".join(sc) if isinstance(sc, list) else str(sc)).split()
        segs = [" ".join(w[i:i + 3]) for i in range(0, len(w), 3)] or ["Silent Signal"]
        st = D / len(segs)
        rows = [(i * st, (i + 1) * st, g) for i, g in enumerate(segs)]
    lines = []
    hw = re.sub(r"#\w+|[{}\\\r\n]", "", str(sd.get("title") or sd.get("topic") or "")).upper().split()[:5]
    if hw: lines.append(f"Dialogue: 0,0:00:00.00,0:00:01.80,Hook,{{\\fad(0,250)}}{' '.join(hw)}")
    for t0, t1, txt in rows:
        ws = re.sub(r"[{}\\\r\n]", " ", txt).split()
        groups = [ws[k:k + 3] for k in range(0, len(ws), 3)] or [ws]
        dt = max(0.15, (t1 - t0)) / len(groups)
        for j, grp in enumerate(groups):
            g0 = max(0.0, min(D - 0.15, t0 + j * dt)); g1 = max(g0 + 0.12, min(D, t0 + (j + 1) * dt))
            st_txt = " ".join((f"{{\\c&H00FFFF00&}}{w}{{\\c&H00FFFFFF&}}" if re.search(r"\d|heart|blood|brain|lung|ear|bone|nerve|vein|death|dead", w, re.I) else f"{{\\c&H0000FFFF&}}{w}{{\\c&H00FFFFFF&}}" if len(w) > 5 else w) for w in grp)
            lines.append(f"Dialogue: 0,{_ts(g0)},{_ts(g1)},Cap,{st_txt}")
    open("/tmp/cap.ass", "w", encoding="utf-8").write(hdr + "\n".join(lines) + "\n")

def stage4_assemble(s, m=None, *args, **kwargs):
    sd = s if isinstance(s, dict) else {}; md = m if isinstance(m, dict) else {}
    wavs = [v for v in md.values() if isinstance(v, str) and v.endswith(".wav") and os.path.exists(v)]
    cands = wavs or sorted(glob.glob("/tmp/*.wav") + glob.glob("*.wav"), key=os.path.getmtime, reverse=True)
    if not cands: raise RuntimeError("No voice WAV found")
    wav = cands[0]
    out = md.get("out") or sd.get("out") or ("/kaggle/working/final_short.mp4" if os.path.isdir("/kaggle/working") else "final_short.mp4")
    D = max(1.0, float(subprocess.check_output(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "default=nk=1:nw=1", wav]).decode().strip()))
    clips = [f"/tmp/clips/c{i}.mp4" for i in range(12)]
    valid = [c for c in clips if os.path.exists(c) and os.path.getsize(c) > 1000]
    if not valid: raise RuntimeError("No clips rendered")
    for c in clips:
        if not (os.path.exists(c) and os.path.getsize(c) > 1000): shutil.copy(valid[0], c)
    _ass(sd, md, D)
    cd = D / 12.0; fc = []
    for i in range(12):
        if i == 0: ef = "fade=t=in:st=0:d=0.14:color=white,scale=w='trunc(iw*(1+0.32*min(t/0.40,1))/2)*2':h='trunc(ih*(1+0.32*min(t/0.40,1))/2)*2':eval=frame,crop=1080:1920,"
        elif i == 8: ef = "format=rgba,rgbashift=rh=-8:bh=8,format=yuv420p,"
        elif i % 2 == 0: ef = "scale=w='trunc(iw*(1+0.08*min(t/2.5,1))/2)*2':h='trunc(ih*(1+0.08*min(t/2.5,1))/2)*2':eval=frame,crop=1080:1920,"
        else: ef = ""
        fc.append(f"[{i}:v]scale=1080:1920:force_original_aspect_ratio=increase,crop=1080:1920,{ef}fps=30,tpad=stop_mode=clone:stop_duration=4,trim=duration={cd:.3f},setpts=PTS-STARTPTS[v{i}]")
    fc.append("".join(f"[v{i}]" for i in range(12)) + "concat=n=12:v=1:a=0[vc];[vc]drawbox=x=0:y=0:w=1080:h=240:color=black@0.42:t=fill,ass=/tmp/cap.ass,format=yuv420p[vout]")
    t8 = round(8 * cd, 3)
    fc.append(f"[12:a]volume=enable='between(t,{max(0,t8-0.28):.3f},{t8:.3f})':volume=0.04,apad=pad_dur=0.10,atrim=duration={D:.3f},asetpts=PTS-STARTPTS,aresample=44100,aformat=sample_fmts=fltp:sample_rates=44100:channel_layouts=mono[va]")
    st = ["[b0]", "[boom]", "[hb1]", "[hb2]", "[liq]", "[crk]", "[rng]"]
    fc.append(f"aevalsrc=exprs='0.06*sin(2*PI*55*t)':s=44100:d={D:.3f},aformat=sample_fmts=fltp:sample_rates=44100:channel_layouts=mono[b0]")
    fc.append(f"aevalsrc=exprs='0.45*exp(-7*t)*sin(2*PI*65*t)':s=44100:d=0.45,apad=whole_dur={D:.3f},aformat=sample_fmts=fltp:sample_rates=44100:channel_layouts=mono[boom]")
    fc.append(f"aevalsrc=exprs='0.22*lt(mod(t,0.9),0.12)*sin(2*PI*62*t)':s=44100:d={D*0.5:.3f},apad=whole_dur={D:.3f},aformat=sample_fmts=fltp:sample_rates=44100:channel_layouts=mono[hb1]")
    fc.append(f"aevalsrc=exprs='0.32*lt(mod(t,0.45),0.10)*sin(2*PI*72*t)':s=44100:d={D*0.5:.3f},adelay={max(1,int(D*500))},apad=whole_dur={D:.3f},aformat=sample_fmts=fltp:sample_rates=44100:channel_layouts=mono[hb2]")
    fc.append(f"anoisesrc=c=pink:a=0.18:d={D:.3f}:r=44100,lowpass=f=480,aformat=sample_fmts=fltp:sample_rates=44100:channel_layouts=mono[liq]")
    fc.append(f"anoisesrc=c=white:a=0.48:d=0.12:r=44100,bandpass=f=1800:width_type=h:width=900,adelay={max(1,int(4*cd*1000))},apad=whole_dur={D:.3f},aformat=sample_fmts=fltp:sample_rates=44100:channel_layouts=mono[crk]")
    fc.append(f"aevalsrc=exprs='0.04*sin(2*PI*3400*t)':s=44100:d=2.5,afade=t=in:d=0.3,afade=t=out:st=1.7:d=0.8,adelay={max(1,int(5*cd*1000))},apad=whole_dur={D:.3f},aformat=sample_fmts=fltp:sample_rates=44100:channel_layouts=mono[rng]")
    for i in range(1, 12):
        st.append(f"[w{i}]")
        fc.append(f"anoisesrc=c=pink:a=0.28:d=0.16:r=44100,bandpass=f=900:width_type=h:width=600,afade=t=out:st=0:d=0.16,adelay={max(1,int(i*cd*1000))},apad=whole_dur={D:.3f},aformat=sample_fmts=fltp:sample_rates=44100:channel_layouts=mono[w{i}]")
    fc.append("".join(st) + f"amix=inputs={len(st)}:duration=first:normalize=0[sfx];[va][sfx]amix=inputs=2:duration=first:normalize=0,acompressor=threshold=0.126:ratio=3:attack=5:release=100,loudnorm=I=-16:TP=-1.5,aresample=44100,aformat=channel_layouts=stereo[aout]")
    open("/tmp/fc.txt", "w", encoding="utf-8").write(";\n".join(fc))
    cmd = ["ffmpeg", "-y"] + sum([["-i", c] for c in clips], []) + ["-i", wav, "-filter_complex_script", "/tmp/fc.txt", "-map", "[vout]", "-map", "[aout]", "-c:v", "libx264", "-preset", "fast", "-crf", "20", "-c:a", "aac", "-b:a", "192k", "-shortest", out]
    res = subprocess.run(cmd, capture_output=True, text=True)
    if res.returncode != 0: print(res.stderr[-800:]); raise RuntimeError("Stage 4 failed")
    return out
