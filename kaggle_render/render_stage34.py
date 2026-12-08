import gc, os, re, shutil, subprocess, sys
import torch

MED_STYLE = (
    "3D medical cutaway CGI animation, Zack D Films aesthetic, translucent matte human anatomy cross-section, "
    "glistening wet internal tissues, volumetric subsurface scattering, dark teal studio rim lighting, macro lens, ultra detailed"
)
EXT_STYLE = (
    "3D stylized semi-realistic character animation, Zack D Films aesthetic, expressive young adult character, "
    "dramatic studio rim lighting, crisp subsurface skin, 8k Unreal Engine 5 render"
)
NEG = "blurry, watermark, text, logo, extra limbs, distorted anatomy, flat 2d cartoon, low resolution, jpeg artifacts"
INT_RE = re.compile(
    r"(organ|heart|lung|brain|stomach|liver|kidney|vessel|artery|vein|nerve|cell|blood|muscle|bone|tissue|"
    r"anatomy|inside|internal|cutaway|microscop|esophagus|trachea|gut|intestine|spine|skull|rib|eye|ear|tooth|membrane)",
    re.I
)

def _opt(p):
    for m in ("enable_vae_slicing", "enable_vae_tiling"):
        if hasattr(p, m):
            getattr(p, m)()
    v = getattr(p, "vae", None)
    if v is not None:
        for m in ("enable_slicing", "enable_tiling"):
            if hasattr(v, m):
                getattr(v, m)()

def _ensure_wan_deps():
    need = []
    for pkg in ("ftfy", "sentencepiece"):
        try:
            __import__(pkg)
        except ImportError:
            need.append(pkg)
    if need:
        subprocess.run([sys.executable, "-m", "pip", "install", "-q"] + need, check=True)

def _frames_to_mp4(frames, out_path, fps, target_dur):
    w, h = frames[0].size
    cmd = [
        "ffmpeg", "-y", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{w}x{h}", "-r", str(fps),
        "-i", "-", "-stream_loop", "-1", "-vf", "scale=1080:1920:force_original_aspect_ratio=increase,crop=1080:1920,setsar=1",
        "-t", f"{target_dur:.3f}", "-c:v", "libx264", "-preset", "fast", "-crf", "20", "-pix_fmt", "yuv420p", out_path
    ]
    proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
    for fr in frames:
        proc.stdin.write(fr.convert("RGB").tobytes())
    proc.stdin.close()
    _, err = proc.communicate()
    if proc.returncode != 0:
        raise RuntimeError("FFmpeg frame write failed: " + err.decode("utf-8", errors="ignore")[-400:])

def _write_looped_mp4(frames, out_path, fps, target_dur):
    tmp = out_path + ".raw.mp4"
    w, h = frames[0].size
    p = subprocess.Popen([
        "ffmpeg", "-y", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{w}x{h}", "-r", str(fps),
        "-i", "-", "-c:v", "libx264", "-preset", "ultrafast", "-crf", "16", "-pix_fmt", "yuv420p", tmp
    ], stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
    for fr in frames:
        p.stdin.write(fr.convert("RGB").tobytes())
    p.stdin.close()
    _, err = p.communicate()
    if p.returncode != 0:
        raise RuntimeError(err.decode("utf-8", errors="ignore")[-400:])
    subprocess.run([
        "ffmpeg", "-y", "-stream_loop", "-1", "-i", tmp, "-t", f"{target_dur:.3f}",
        "-vf", "scale=1080:1920:force_original_aspect_ratio=increase,crop=1080:1920,setsar=1,fps=24",
        "-c:v", "libx264", "-preset", "fast", "-crf", "19", "-pix_fmt", "yuv420p", out_path
    ], check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    if os.path.exists(tmp):
        os.remove(tmp)

def _is_internal(p_str):
    return p_str.strip().startswith("[INT]") or (not p_str.strip().startswith("[EXT]") and bool(INT_RE.search(p_str)))

def stage3_render(s, m):
    os.makedirs("/tmp/clips", exist_ok=True)
    vps = s["visual_prompts"][:12]
    total_dur = max(20.0, float(m["duration"]))
    beat_dur = total_dur / len(vps)

    from PIL import Image
    from transformers import CLIPVisionModelWithProjection
    from diffusers import StableDiffusionPipeline, AnimateDiffPipeline, MotionAdapter, DDIMScheduler

    sd = StableDiffusionPipeline.from_pretrained("emilianJR/epiCRealism", safety_checker=None, torch_dtype=torch.float16).to("cuda")
    _opt(sd)
    ref_prompt = f"{EXT_STYLE}, clean front-quarter portrait of a young adult male wearing plain dark grey t-shirt, neutral studio background"
    ref_img = sd(ref_prompt, negative_prompt=NEG, width=512, height=768, num_inference_steps=24, generator=torch.Generator("cuda").manual_seed(777)).images[0]
    ref_img.save("/tmp/char_ref.png")
    del sd
    gc.collect()
    torch.cuda.empty_cache()

    img_enc = CLIPVisionModelWithProjection.from_pretrained("h94/IP-Adapter", subfolder="models/image_encoder", torch_dtype=torch.float16)
    try:
        adapter = MotionAdapter.from_pretrained("guoyww/animatediff-motion-adapter-v1-5-3", torch_dtype=torch.float16)
    except Exception:
        adapter = MotionAdapter.from_pretrained("guoyww/animatediff-motion-adapter-v1-5-2", torch_dtype=torch.float16)

    ad = AnimateDiffPipeline.from_pretrained("emilianJR/epiCRealism", motion_adapter=adapter, image_encoder=img_enc, torch_dtype=torch.float16)
    ad.safety_checker = None
    ad.scheduler = DDIMScheduler.from_config(ad.scheduler.config, beta_schedule="linear", steps_offset=1, clip_sample=False)
    ad.to("cuda")
    ad.load_ip_adapter("h94/IP-Adapter", subfolder="models", weight_name="ip-adapter_sd15.safetensors")
    ad.to("cuda")
    _opt(ad)

    for idx, raw_p in enumerate(vps):
        internal = _is_internal(raw_p)
        clean_p = re.sub(r"^\[(EXT|INT)\]\s*", "", raw_p).strip()
        style = MED_STYLE if internal else EXT_STYLE
        ad.set_ip_adapter_scale(0.0 if internal else 0.62)
        out = ad(
            prompt=f"{style}, {clean_p}",
            negative_prompt=NEG,
            ip_adapter_image=ref_img,
            width=512,
            height=768,
            num_frames=16,
            num_inference_steps=20,
            guidance_scale=7.5,
            generator=torch.Generator("cuda").manual_seed(100 + idx)
        ).frames[0]
        _write_looped_mp4(out, f"/tmp/clips/clip_{idx:02d}.mp4", fps=8, target_dur=beat_dur)

    del ad, adapter, img_enc
    gc.collect()
    torch.cuda.empty_cache()

    try:
        _ensure_wan_deps()
        from diffusers import AutoencoderKLWan, WanPipeline
        from diffusers.schedulers.scheduling_unipc_multistep import UniPCMultistepScheduler
        wan_id = "Wan-AI/Wan2.1-T2V-1.3B-Diffusers"
        vae = AutoencoderKLWan.from_pretrained(wan_id, subfolder="vae", torch_dtype=torch.float32)
        wan = WanPipeline.from_pretrained(wan_id, vae=vae, torch_dtype=torch.float16)
        wan.scheduler = UniPCMultistepScheduler.from_config(wan.scheduler.config, flow_shift=3.0)
        _opt(wan)
        wan.enable_model_cpu_offload()
        int_idxs = [i for i, p in enumerate(vps) if _is_internal(p)]
        hero_idxs = [0]
        for cand in (int_idxs[len(int_idxs)//2:] if int_idxs else [6, 9]):
            if cand not in hero_idxs and len(hero_idxs) < 3:
                hero_idxs.append(cand)
        for idx in hero_idxs:
            clean_p = re.sub(r"^\[(EXT|INT)\]\s*", "", vps[idx]).strip()
            style = MED_STYLE if _is_internal(vps[idx]) else EXT_STYLE
            frames = wan(
                prompt=f"{style}, {clean_p}",
                negative_prompt=NEG,
                width=480,
                height=832,
                num_frames=33,
                num_inference_steps=22,
                guidance_scale=5.5,
                generator=torch.Generator("cuda").manual_seed(500 + idx)
            ).frames[0]
            _write_looped_mp4(frames, f"/tmp/clips/clip_{idx:02d}.mp4", fps=16, target_dur=beat_dur)
        del wan, vae
    except Exception as e:
        print("Wan2.1 hero upgrade fallback to AnimateDiff clips:", e)
    gc.collect()
    torch.cuda.empty_cache()

def _ass_time(sec):
    sec = max(0.0, float(sec))
    h = int(sec // 3600)
    m = int((sec % 3600) // 60)
    s = sec % 60.0
    return f"{h}:{m:02d}:{s:05.2f}"

def _ass_esc(t):
    return t.replace("\\", "").replace("{", "(").replace("}", ")").strip()

def _build_ass(s, m):
    lines = [
        "[Script Info]",
        "ScriptType: v4.00+",
        "PlayResX: 1080",
        "PlayResY: 1920",
        "WrapStyle: 2",
        "",
        "[V4+ Styles]",
        "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding",
        "Style: Default,DejaVu Sans,84,&H00FFFFFF,&H0000FFFF,&H00000000,&H90000000,-1,0,0,0,100,100,0,0,1,6,2,2,50,50,360,1",
        "Style: Hook,DejaVu Sans,76,&H0000FFFF,&H0000FFFF,&H00000000,&HC8000000,-1,0,0,0,100,100,0,0,3,14,0,8,40,40,170,1",
        "",
        "[Events]",
        "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text"
    ]
    hb = _ass_esc(s.get("hook_banner", "INSIDE YOUR BODY"))
    lines.append(f"Dialogue: 1,0:00:00.00,0:00:01.85,Hook,,0,0,0,,{{\\fad(80,150)}}{hb}")
    for ch in m["chunks"]:
        words = _ass_esc(ch["text"]).split()
        if not words:
            continue
        st, en = float(ch["start"]), float(ch["end"])
        span = max(0.25, en - st)
        groups = [words[i:i+3] for i in range(0, len(words), 3)]
        step = span / len(groups)
        for gi, grp in enumerate(groups):
            gs = st + gi * step
            ge = st + (gi + 1) * step
            txt = " ".join(grp).upper()
            lines.append(f"Dialogue: 0,{_ass_time(gs)},{_ass_time(ge)},Default,,0,0,0,,{{\\t(0,80,\\fscx112\\fscy112)\\t(80,180,\\fscx100\\fscy100)}}{txt}")
    open("/tmp/subs.ass", "w", encoding="utf-8").write("\n".join(lines))

def stage4_assemble(s, m):
    _build_ass(s, m)
    total = max(20.0, float(m["duration"]))
    beat = total / 12.0
    tc = round(0.72 * total, 2)
    dip_s = max(0.5, round(tc - 0.28, 2))
    inputs = ["-i", m["wav"]]
    vfilters = []
    vconcat = []
    for i in range(12):
        inputs.extend(["-i", f"/tmp/clips/clip_{i:02d}.mp4"])
        vi = i + 1
        expr = f"(1+0.10*t/{beat:.3f})" if i % 2 == 0 else f"max(1.0,1.10-0.10*t/{beat:.3f})"
        flash = ",fade=t=in:st=0:d=0.14:color=white" if i == 0 else ""
        vfilters.append(
            f"[{vi}:v]scale=w='trunc(1080*{expr}/2)*2':h='trunc(1920*{expr}/2)*2':eval=frame,"
            f"crop=1080:1920,setsar=1{flash}[v{i}]"
        )
        vconcat.append(f"[v{i}]")

    vchain = ";".join(vfilters) + ";" + "".join(vconcat) + f"concat=n=12:v=1:a=0[vcat];"
    vchain += f"[vcat]format=rgb24,rgbashift=rh=12:bh=-12:enable='between(t,{tc},{tc+0.28:.2f})',format=yuv420p,ass=/tmp/subs.ass[vout]"

    sfx_src = [
        f"aevalsrc='0.7*sin(2*PI*(95-60*t)*t)*exp(-7*t)':s=44100:d=0.50[sb0]",
        f"anoisesrc=c=brown:r=44100:d={total:.3f},lowpass=f=130,volume=0.16[drone]",
        f"aevalsrc='0.35*sin(2*PI*55*t)*max(0,sin(2*PI*(1.8+1.5*t)*t))':s=44100:d={total:.3f},atrim={0.40*total:.2f}:{0.72*total:.2f},adelay={int(0.40*total*1000)}|{int(0.40*total*1000)}[hb]",
        f"anoisesrc=c=pink:r=44100:d=0.45,bandpass=f=750:w=400,volume=0.32,adelay={int(tc*1000)}|{int(tc*1000)}[sq]",
        f"aevalsrc='0.28*sin(2*PI*3400*t)*exp(-2.8*t)':s=44100:d=1.20,adelay={int(tc*1000)}|{int(tc*1000)}[ring]"
    ]
    sfx_tags = ["[sb0]", "[drone]", "[hb]", "[sq]", "[ring]"]
    for k in range(1, 12):
        ms = int(k * beat * 1000)
        sfx_src.append(f"anoisesrc=c=white:r=44100:d=0.18,bandpass=f=1200:w=800,afade=t=in:d=0.05,afade=t=out:st=0.08:d=0.10,volume=0.22,adelay={ms}|{ms}[w{k}]")
        sfx_tags.append(f"[w{k}]")

    n_sfx = len(sfx_tags)
    achain = (
        ";".join(sfx_src) + ";" +
        "".join(sfx_tags) + f"amix=inputs={n_sfx}:duration=longest:normalize=0,aformat=channel_layouts=stereo,volume='if(between(t,{dip_s},{tc}),0.05,1.0)':eval=frame[sfx];"
        f"[0:a]aresample=44100,aformat=sample_fmts=fltp:channel_layouts=stereo,volume=1.05[vo];"
        f"[vo][sfx]amix=inputs=2:duration=first:normalize=0,alimiter=limit=0.95,loudnorm=I=-14:TP=-1.5:LRA=7[aout]"
    )

    out_mp4 = "/kaggle/working/final_short.mp4"
    cmd = [
        "ffmpeg", "-y", *inputs,
        "-filter_complex", vchain + ";" + achain,
        "-map", "[vout]", "-map", "[aout]",
        "-c:v", "libx264", "-preset", "fast", "-crf", "19", "-pix_fmt", "yuv420p",
        "-c:a", "aac", "-b:a", "192k", "-ar", "44100",
        "-t", f"{total:.3f}", out_mp4
    ]
    res = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    if res.returncode != 0:
        raise RuntimeError("Stage 4 FFmpeg failed:\n" + res.stderr.decode("utf-8", errors="ignore")[-800:])
    print("Stage 4 Output OK:", out_mp4, os.path.getsize(out_mp4))
