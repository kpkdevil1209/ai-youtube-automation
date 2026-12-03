import os, re, gc, subprocess, torch
from diffusers import StableDiffusionPipeline, AnimateDiffPipeline, MotionAdapter, EulerDiscreteScheduler
from diffusers.utils import export_to_video
from transformers import CLIPVisionModelWithProjection
from huggingface_hub import hf_hub_download
from safetensors.torch import load_file

BASE = "emilianJR/epiCRealism"
STYLE = "Realistic 3D medical animation, translucent human anatomy, clean studio lighting, no cartoon monsters or deformed limbs"
NEG = "child, kid, baby, boy, detached legs, monster, smile, laughing, deformed limbs, changing hair, cartoon, 2d, text, watermark, blurry"
CHAR = "30-year-old bald adult man in gray crewneck t-shirt, realistic 3D medical animation character, neutral studio lighting, centered single subject, solo"
ANGLES = ["establishing 3/4 wide shot", "medium front shot", "tight extreme close-up face", "over-the-shoulder shot", "low angle tilted shot", "top-down bird-eye view"]
ORGANS = [
    (r"blood|cell|vein|arter|vessel|clot", "microscopic 3D medical animation inside glowing human blood vessel, red blood cells rushing through pulsing artery"),
    (r"heart|beat|pulse|pump|chest|cardiac", "translucent human chest X-ray cutaway showing realistic 3D beating heart muscle pumping blood inside ribcage"),
    (r"brain|neuron|nerve|synap|skull|mind|hallucinat", "translucent human skull cutaway showing glowing 3D brain cortex and rapid electric neuron sparks"),
    (r"ear|hear|sound|ring|drum|silent|ech|quiet", "macro 3D medical cutaway inside human ear canal showing vibrating eardrum and glowing cochlear hair cells"),
    (r"stomach|acid|gut|digest|nausea|swallow", "translucent abdomen cutaway showing glowing 3D stomach churning digestive acid and contracting walls"),
    (r"lung|breath|air|oxygen|chok|suffocat", "translucent torso X-ray cutaway showing twin 3D lungs expanding and collapsing rapidly inside ribcage"),
    (r"bone|joint|shoulder|knee|neck|crack|dislocat|fractur", "translucent 3D skeletal cutaway showing bones and joint ligaments snapping and shifting under pressure"),
    (r"eye|pupil|retina|vision|blind|blink", "macro 3D medical cutaway inside human eyeball showing iris constricting and optic nerve glowing"),
    (r"skin|sweat|pore|burn|cold|freez|frost", "microscopic 3D cutaway of human skin layers showing sweat glands and capillaries constricting"),
]

def _mood(t):
    s = t.lower()
    if any(k in s for k in ("panic", "terrify", "kill", "die", "stop", "fail", "burst", "ruptur", "explod")):
        return "panicked wide-eyed terrified face, sweating forehead, open gasp"
    if any(k in s for k in ("pain", "ache", "burn", "tear", "snap", "crack", "hurt", "cramp")):
        return "painful grimacing face, clenched jaw, sweating temples, tense neck"
    if any(k in s for k in ("shock", "sudden", "weird", "strange", "dizzy", "ring", "spiral")):
        return "shocked frowning face, raised eyebrows, tense worried stare"
    if any(k in s for k in ("collapse", "weak", "fade", "tired", "pale", "slow")):
        return "exhausted pale face, drooping eyelids, strained breathing"
    return "serious focused neutral face, calm closed mouth"

def _p(t, i, force_int=False):
    org = next((v for pat, v in ORGANS if re.search(pat, t.lower())), "")
    if org or force_int:
        v = org or f"translucent human body X-ray cutaway showing internal glowing organs reacting violently to {t[:65]}"
        return f"{v}, {STYLE}", True
    act = re.sub(r"[^a-zA-Z0-9 ,.-]", "", t)[:80]
    return f"{CHAR}, {_mood(t)}, {ANGLES[i % len(ANGLES)]}, physically reacting to {act}, {STYLE}", False

def _clr():
    gc.collect()
    if torch.cuda.is_available():
        torch.cuda.empty_cache()

def stage3_render(beats, hs=(1, 4, 8), *args, **kwargs):
    os.makedirs("/tmp/clips", exist_ok=True)
    tx = [(b["text"] if isinstance(b, dict) else str(b)) for b in beats[:12]]
    while len(tx) < 12:
        tx.append(tx[-1] if tx else "human body reacting internally")
    hs_set = set(hs or [])
    prms = [_p(tx[i], i, i in hs_set) for i in range(12)]
    clips = [f"/tmp/clips/c{i}.mp4" for i in range(12)]

    sp = StableDiffusionPipeline.from_pretrained(BASE, torch_dtype=torch.float16, safety_checker=None, requires_safety_checker=False).to("cuda")
    ref = sp(f"{CHAR}, front portrait, neutral face, {STYLE}", negative_prompt=NEG, width=512, height=512, num_inference_steps=20, generator=torch.Generator("cuda").manual_seed(42)).images[0]
    ref.save("/tmp/char_ref.png")
    del sp; _clr()

    if hs_set:
        try:
            from diffusers import WanPipeline
            wp = WanPipeline.from_pretrained("Wan-AI/Wan2.1-T2V-1.3B-Diffusers", torch_dtype=torch.float16)
            wp.enable_model_cpu_offload(); wp.enable_vae_slicing()
            for i in sorted(hs_set):
                if i < 12 and prms[i][1]:
                    fr = wp(prompt=prms[i][0], negative_prompt=NEG, height=480, width=480, num_frames=25, num_inference_steps=12, guidance_scale=5.0).frames[0]
                    export_to_video(fr, clips[i], fps=12)
            del wp; _clr()
        except Exception as e:
            print("Wan fallback:", e); _clr()

    enc = CLIPVisionModelWithProjection.from_pretrained("h94/IP-Adapter", subfolder="models/image_encoder", torch_dtype=torch.float16)
    ad = MotionAdapter().to("cuda", torch.float16)
    ad.load_state_dict(load_file(hf_hub_download("ByteDance/AnimateDiff-Lightning", "animatediff_lightning_8step_diffusers.safetensors"), device="cuda"))
    pipe = AnimateDiffPipeline.from_pretrained(BASE, motion_adapter=ad, image_encoder=enc, torch_dtype=torch.float16).to("cuda")
    pipe.scheduler = EulerDiscreteScheduler.from_config(pipe.scheduler.config, timestep_spacing="trailing", beta_schedule="linear")
    pipe.enable_vae_slicing()
    pipe.load_ip_adapter("h94/IP-Adapter", subfolder="models", weight_name="ip-adapter_sd15.safetensors")
    for i in range(12):
        if os.path.exists(clips[i]) and os.path.getsize(clips[i]) > 1000:
            continue
        pipe.set_ip_adapter_scale(0.0 if prms[i][1] else 0.62)
        fr = pipe(prompt=prms[i][0], negative_prompt=NEG, ip_adapter_image=ref, num_frames=16, height=672, width=384, num_inference_steps=8, guidance_scale=1.5).frames[0]
        export_to_video(fr, clips[i], fps=8)
    del pipe, enc, ad; _clr()
    return clips

def _ts(s):
    return f"{int(s//3600)}:{int((s%3600)//60):02d}:{s%60:05.2f}"

def _ass(beats, chunks, D):
    hdr = "[Script Info]\nScriptType: v4.00+\nPlayResX: 1080\nPlayResY: 1920\n\n[V4+ Styles]\nFormat: Name,Fontname,Fontsize,PrimaryColour,OutlineColour,BackColour,Bold,Italic,Underline,StrikeOut,ScaleX,ScaleY,Spacing,Angle,BorderStyle,Outline,Shadow,Alignment,MarginL,MarginR,MarginV,Encoding\nStyle: Cap,DejaVu Sans,74,&H00FFFFFF,&H00000000,&H80000000,-1,0,0,0,100,100,0,0,1,5,3,2,50,50,290,1\n\n[Events]\nFormat: Layer,Start,End,Style,Text\n"
    rows = []
    if chunks:
        for c in chunks:
            t0, t1, txt = (c["start"], c["end"], c["text"]) if isinstance(c, dict) else (c[1], c[2], c[0]) if isinstance(c[0], str) else (c[0], c[1], c[2])
            rows.append((float(t0), float(t1), str(txt).strip()))
    else:
        step = D / max(len(beats), 1)
        rows = [(i * step, (i + 1) * step, str(b).strip()) for i, b in enumerate(beats) if str(b).strip()]
    lines = []
    for t0, t1, txt in rows:
        words = re.sub(r"[{}\n]", " ", txt).split()
        styled = " ".join((f"{{\\c&H00FFFF00&}}{w}{{\\c&H00FFFFFF&}}" if re.search(r"\d|heart|blood|brain|lung|ear|bone", w, re.I) else f"{{\\c&H0000FFFF&}}{w}{{\\c&H00FFFFFF&}}" if len(w) > 6 else w) for w in words[:10])
        lines.append(f"Dialogue: 0,{_ts(max(0,t0))},{_ts(min(D,t1))},Cap,{styled}")
    open("/tmp/cap.ass", "w").write(hdr + "\n".join(lines) + "\n")

def stage4_assemble(clips, *args, **kwargs):
    wav = kwargs.get("wav") or kwargs.get("aud_path") or next((a for a in args if isinstance(a, str) and a.endswith(".wav")), "/tmp/voice.wav")
    out = kwargs.get("out") or kwargs.get("out_path") or next((a for a in args if isinstance(a, str) and a.endswith(".mp4")), "/kaggle/working/final_short.mp4" if os.path.isdir("/kaggle/working") else "final_short.mp4")
    D = float(kwargs.get("aud_dur") or kwargs.get("dur") or next((a for a in args if isinstance(a, (int, float))), 0) or subprocess.check_output(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "default=nk=1:nw=1", wav]).decode().strip())
    beats = kwargs.get("beats") or next((a for a in args if isinstance(a, list) and a and isinstance(a[0], str)), [])
    chunks = kwargs.get("chunks") or next((a for a in args if isinstance(a, list) and a and not isinstance(a[0], str)), None)
    _ass(beats, chunks, D)
    cd = D / 12.0
    fc = []
    for i in range(12):
        ef = "scale=w='if(lt(t,0.45),iw*(1+0.6*t),iw*1.27)':h='if(lt(t,0.45),ih*(1+0.6*t),ih*1.27)':eval=frame,crop=1080:1920," if i == 0 else "format=rgba,rgbashift=rh=-6:bh=6,format=yuv420p," if i == 8 else ""
        fc.append(f"[{i}:v]scale=1080:1920:force_original_aspect_ratio=increase,crop=1080:1920,{ef}fps=30,tpad=stop_mode=clone:stop_duration=4,trim=duration={cd:.3f},setpts=PTS-STARTPTS[v{i}]")
    fc.append("".join(f"[v{i}]" for i in range(12)) + "concat=n=12:v=1:a=0[vc];[vc]drawbox=x=0:y=0:w=1080:h=220:color=black@0.35:t=fill,ass=/tmp/cap.ass,format=yuv420p[vout]")
    t8 = round(8 * cd, 3)
    fc.append(f"[12:a]volume=enable='between(t,{max(0,t8-0.25):.3f},{t8:.3f})':volume=0.05,apad=pad_dur=0.10,atrim=duration={D:.3f},asetpts=PTS-STARTPTS,aformat=sample_fmts=fltp:sample_rates=44100:channel_layouts=mono[va]")
    st = ["[b0]", "[hb1]", "[hb2]", "[liq]", "[crk]", "[rng]"]
    fc.append(f"aevalsrc=exprs='0.06*sin(2*PI*55*t)':s=44100:d={D:.3f},aformat=sample_fmts=fltp:sample_rates=44100:channel_layouts=mono[b0]")
    fc.append(f"aevalsrc=exprs='0.22*lt(mod(t,0.9),0.12)*sin(2*PI*62*t)':s=44100:d={D*0.5:.3f},apad=whole_dur={D:.3f},aformat=sample_fmts=fltp:sample_rates=44100:channel_layouts=mono[hb1]")
    fc.append(f"aevalsrc=exprs='0.30*lt(mod(t,0.45),0.10)*sin(2*PI*72*t)':s=44100:d={D*0.5:.3f},adelay={max(1,int(D*500))}:all=1,apad=whole_dur={D:.3f},aformat=sample_fmts=fltp:sample_rates=44100:channel_layouts=mono[hb2]")
    fc.append(f"anoisesrc=c=pink:a=0.18:d={D:.3f}:r=44100,lowpass=f=480,aformat=sample_fmts=fltp:sample_rates=44100:channel_layouts=mono[liq]")
    fc.append(f"anoisesrc=c=white:a=0.45:d=0.12:r=44100,bandpass=f=1800:width_type=h:width=900,adelay={max(1,int(4*cd*1000))}:all=1,apad=whole_dur={D:.3f},aformat=sample_fmts=fltp:sample_rates=44100:channel_layouts=mono[crk]")
    fc.append(f"aevalsrc=exprs='0.04*sin(2*PI*3400*t)':s=44100:d=2.5,afade=t=in:d=0.3,afade=t=out:st=1.7:d=0.8,adelay={max(1,int(5*cd*1000))}:all=1,apad=whole_dur={D:.3f},aformat=sample_fmts=fltp:sample_rates=44100:channel_layouts=mono[rng]")
    for i in range(1, 12):
        st.append(f"[w{i}]")
        fc.append(f"anoisesrc=c=pink:a=0.28:d=0.16:r=44100,bandpass=f=900:width_type=h:width=600,afade=t=out:d=0.16,adelay={max(1,int(i*cd*1000))}:all=1,apad=whole_dur={D:.3f},aformat=sample_fmts=fltp:sample_rates=44100:channel_layouts=mono[w{i}]")
    fc.append("".join(st) + f"amix=inputs={len(st)}:duration=first:normalize=0[sfx];[va][sfx]amix=inputs=2:duration=first:normalize=0,acompressor=threshold=0.126:ratio=3:attack=5:release=100,loudnorm=I=-16:TP=-1.5,aformat=channel_layouts=stereo[aout]")
    open("/tmp/fc.txt", "w").write(";\n".join(fc))
    cmd = ["ffmpeg", "-y"] + sum([["-i", c] for c in clips[:12]], []) + ["-i", wav, "-filter_complex_script", "/tmp/fc.txt", "-map", "[vout]", "-map", "[aout]", "-c:v", "libx264", "-preset", "fast", "-crf", "20", "-c:a", "aac", "-b:a", "192k", "-shortest", out]
    res = subprocess.run(cmd, capture_output=True, text=True)
    if res.returncode != 0:
        print(res.stderr[-800:]); raise RuntimeError("Stage 4 failed")
    return out
