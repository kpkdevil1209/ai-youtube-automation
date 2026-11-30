import os, re, gc, json, subprocess
from pathlib import Path

P, OUT = Path, "/kaggle/working"
MASCOT = "stylized smooth bald 3D mannequin guy wearing plain grey t-shirt"
POWER_RE = re.compile(r"^(DEAD|DIE|DEATH|KILL|BRAIN|HEART|BLOOD|STOMACH|ACID|CRUSH|SNAP|MELT|EXPLODE|BURN|TRAP|TRAPPED|NEVER|INSTANT|FOREVER|HOLE|BONE|CHOKE|SUFFOCATE|TOXIC|FATAL|SHOCK|BLIND|BURST|PRESSURE|INSIDE|MAGNET|MAGNETS|COLLAPSE|FREEZE|BOIL|VAULT|POP|NECK|SNEEZE|ARTERY|LUNGS|TEETH|EAR)$")

def sh(c, env=None): return subprocess.run(c, shell=isinstance(c, str), env=env, check=True)
def dur_of(f): return float(subprocess.check_output(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "default=noprint_wrappers=1:nokey=1", f]).decode().strip())
def fmt(s): return f"{int(s//3600)}:{int((s%3600)//60):02d}:{s%60:05.2f}"
def sw(t): return " ".join(("{\\c&H0000D7FF&\\fscx116\\fscy116}" + w.upper() + "{\\c&H00FFFFFF&\\fscx108\\fscy108}") if POWER_RE.match(re.sub(r"[^A-Z]", "", w.upper())) else w.upper() for w in t.split())

def stage3_render(sc):
    sh(["pip", "install", "-q", "--no-warn-script-location", "diffusers>=0.32.0", "transformers>=4.44,<5", "accelerate", "safetensors", "peft>=0.13.0", "imageio[ffmpeg]"])
    import torch; from huggingface_hub import hf_hub_download, list_repo_files, snapshot_download
    hf_hub_download("ByteDance/AnimateDiff-Lightning", "animatediff_lightning_8step_diffusers.safetensors"); base = "stablediffusionapi/disney-pixar-cartoon"
    try: snapshot_download(base)
    except Exception: base = "Lykon/dreamshaper-8"; snapshot_download(base)
    prompts = [f"clean minimalist cyan-blue studio backdrop, {MASCOT}, glossy 3D Pixar medical CGI, subsurface scattering, rim light, " + ("centered dramatic shock close-up, " if i == 0 else "") + ("translucent glowing X-ray cutaway view, " if i % 2 else "") + ("glowing crimson red danger highlight on affected area, " if i in (0, 4, 6, 9) else "") + f"{p}, no text, no watermark" for i, p in enumerate(sc["visual_prompts"][:10])]
    P("/tmp/prompts.json").write_text(json.dumps(prompts)); wan_id, h_idx, wan_ok, lora_p = "Wan-AI/Wan2.1-T2V-1.3B-Diffusers", [0, 1, 6, 9], False, ""
    try:
        snapshot_download(wan_id); lr = "AlekseyCalvin/Wan1.3B_CausVid_LoRA_MisubiDiffusers_Conversion"; fs = [f for f in list_repo_files(lr) if f.endswith(".safetensors")]
        lora_p = hf_hub_download(lr, fs[0]) if fs else hf_hub_download("Kijai/WanVideo_comfy", "Wan21_CausVid_bidirect2_T2V_1_3B_lora_rank32.safetensors")
        from transformers import AutoTokenizer, UMT5EncoderModel
        tok, te = AutoTokenizer.from_pretrained(wan_id, subfolder="tokenizer"), UMT5EncoderModel.from_pretrained(wan_id, subfolder="text_encoder", torch_dtype=torch.bfloat16).to("cuda:0")
        with torch.no_grad(): embs = {i: te(**{k: v.to("cuda:0") for k, v in tok([prompts[i]], padding="max_length", max_length=226, truncation=True, return_tensors="pt").items()}).last_hidden_state.cpu() for i in h_idx}
        torch.save(embs, "/tmp/wan_embs.pt"); del tok, te; gc.collect(); torch.cuda.empty_cache(); wan_ok = True
    except Exception as e: print(f"Wan prep skipped: {e}")
    P("/tmp/wk.py").write_text("\n".join([
        "import os,sys,gc,json,torch", "from diffusers import AnimateDiffPipeline,MotionAdapter,EulerDiscreteScheduler", "from diffusers.utils import export_to_video",
        "from huggingface_hub import hf_hub_download; from safetensors.torch import load_file",
        "prompts=json.load(open('/tmp/prompts.json')); hs=[int(x) for x in sys.argv[1].split(',') if x]; ans=[int(x) for x in sys.argv[2].split(',') if x]",
        f"wan_ok,wan_id,lora_p,base={wan_ok!r},'{wan_id}','{lora_p}','{base}'",
        "if wan_ok and hs:", "    try:", "        from diffusers import AutoencoderKLWan,WanPipeline,UniPCMultistepScheduler",
        "        embs=torch.load('/tmp/wan_embs.pt',map_location='cpu'); pipe=WanPipeline.from_pretrained(wan_id,vae=AutoencoderKLWan.from_pretrained(wan_id,subfolder='vae',torch_dtype=torch.float32),text_encoder=None,torch_dtype=torch.bfloat16)",
        "        pipe.scheduler=UniPCMultistepScheduler.from_config(pipe.scheduler.config,flow_shift=3.0); pipe.to('cuda')",
        "        if lora_p: pipe.load_lora_weights(lora_p); pipe.fuse_lora(lora_scale=1.0)", "        pipe.text_encoder=type('D',(),{'dtype':torch.bfloat16})()",
        "        for m in ('enable_vae_slicing','enable_vae_tiling'):", "            if hasattr(pipe,m): getattr(pipe,m)()",
        "        for i in hs:", "            with torch.inference_mode(): fr=pipe(prompt_embeds=embs[i].to('cuda'),height=640,width=368,num_frames=17,num_inference_steps=6,guidance_scale=1.0,generator=torch.Generator('cuda').manual_seed(100+i)).frames[0]",
        "            export_to_video(fr,f'/tmp/c_{i}.mp4',fps=10)", "        del pipe,embs; gc.collect(); torch.cuda.empty_cache()",
        "    except Exception as e: print('Wan fallback:',e); ans.extend(i for i in hs if not os.path.exists(f'/tmp/c_{i}.mp4')); gc.collect(); torch.cuda.empty_cache()",
        "elif hs: ans.extend(hs)",
        "if ans:", "    ad=MotionAdapter().to('cuda',torch.float16); ad.load_state_dict(load_file(hf_hub_download('ByteDance/AnimateDiff-Lightning','animatediff_lightning_8step_diffusers.safetensors'),device='cuda'))",
        "    pipe=AnimateDiffPipeline.from_pretrained(base,motion_adapter=ad,torch_dtype=torch.float16); pipe.scheduler=EulerDiscreteScheduler.from_config(pipe.scheduler.config,timestep_spacing='trailing',beta_schedule='linear')",
        "    for m in ('enable_vae_slicing','enable_attention_slicing'):", "        if hasattr(pipe,m): getattr(pipe,m)()",
        "    pipe.to('cuda'); neg='cluttered room, hair, blurry, deformed, watermark, text, 2d'",
        "    for i in sorted(set(ans)):", "        with torch.inference_mode(): fr=pipe(prompt=prompts[i],negative_prompt=neg,height=768,width=448,num_frames=16,num_inference_steps=8,guidance_scale=1.5,generator=torch.Generator('cuda').manual_seed(200+i)).frames[0]",
        "        export_to_video(fr,f'/tmp/c_{i}.mp4',fps=10)",
    ]))
    if len(subprocess.check_output(["nvidia-smi", "-L"]).decode().splitlines()) >= 2:
        with open("/tmp/w0.log", "w") as l0, open("/tmp/w1.log", "w") as l1:
            p0 = subprocess.Popen(["python", "/tmp/wk.py", "0,6", "2,3,4"], env={**os.environ, "CUDA_VISIBLE_DEVICES": "0"}, stdout=l0, stderr=l0)
            p1 = subprocess.Popen(["python", "/tmp/wk.py", "1,9", "5,7,8"], env={**os.environ, "CUDA_VISIBLE_DEVICES": "1"}, stdout=l1, stderr=l1)
            rc0, rc1 = p0.wait(), p1.wait()
        if rc0 or rc1: print("=== W0 ===", *open("/tmp/w0.log").readlines()[-35:], "=== W1 ===", *open("/tmp/w1.log").readlines()[-35:]); raise RuntimeError("GPU worker failed")
    else: sh(["python", "/tmp/wk.py", "0,1,6,9", "2,3,4,5,7,8"], env={**os.environ, "CUDA_VISIBLE_DEVICES": "0"})
    for i in range(10):
        if not os.path.exists(f"/tmp/c_{i}.mp4"): raise RuntimeError(f"Missing clip {i}")

def stage4_assemble(sc, meta):
    dur, cuts = meta["dur"], meta["cuts"]
    P("/tmp/subs.ass").write_text("\n".join([
        "[Script Info]", "ScriptType: v4.00+", "PlayResX: 1080", "PlayResY: 1920", "[V4+ Styles]",
        "Format: Name,Fontname,Fontsize,PrimaryColour,OutlineColour,BackColour,Bold,BorderStyle,Outline,Shadow,Alignment,MarginL,MarginR,MarginV,Encoding",
        "Style: Pop,DejaVu Sans,74,&H00FFFFFF,&H00000000,&H80000000,-1,1,6,3,2,40,40,420,1",
        "Style: Hook,DejaVu Sans,56,&H00FFFFFF,&H000000CC,&H99000000,-1,3,7,0,8,50,50,240,1",
        "[Events]", "Format: Layer,Start,End,Style,Name,MarginL,MarginR,MarginV,Effect,Text", f"Dialogue: 1,0:00:00.00,0:00:02.20,Hook,,0,0,0,,{sc['hook']}",
    ] + [f"Dialogue: 0,{fmt(b['t'])},{fmt(b['e'])},Pop,,0,0,0,,{{\\fscx92\\fscy92\\t(0,85,\\fscx108\\fscy108)}}{sw(re.sub(r'[{}]', '', b['w']))}" for b in meta["beats"]]))
    ins, fp, cats = [], [], []
    mvs = {2: "scale=1188:2112:force_original_aspect_ratio=increase,crop=1188:2112,crop=1080:1920:x='min(t*65,iw-1080)':y='(ih-1920)/2'", 7: "scale=1188:2112:force_original_aspect_ratio=increase,crop=1188:2112,crop=1080:1920:x='min(t*65,iw-1080)':y='(ih-1920)/2'", 3: "scale=1188:2112:force_original_aspect_ratio=increase,crop=1188:2112,crop=1080:1920:x='max(0,iw-1080-t*65)':y='(ih-1920)/2'", 8: "scale=1188:2112:force_original_aspect_ratio=increase,crop=1188:2112,crop=1080:1920:x='max(0,iw-1080-t*65)':y='(ih-1920)/2'", 4: "scale=1140:2026:force_original_aspect_ratio=increase,crop=1140:2026,crop=1080:1920:x='(iw-1080)/2+sin(t*28)*14':y='(ih-1920)/2+cos(t*22)*10'", 1: "scale=1080:1920:force_original_aspect_ratio=increase,crop=1080:1920,scale=w='trunc(iw*max(1.01,1.14-0.07*t)/2)*2':h='trunc(ih*max(1.01,1.14-0.07*t)/2)*2':eval=frame,crop=1080:1920", 5: "scale=1080:1920:force_original_aspect_ratio=increase,crop=1080:1920,scale=w='trunc(iw*max(1.01,1.14-0.07*t)/2)*2':h='trunc(ih*max(1.01,1.14-0.07*t)/2)*2':eval=frame,crop=1080:1920"}
    d_mv = "scale=1080:1920:force_original_aspect_ratio=increase,crop=1080:1920,scale=w='trunc(iw*(1+0.11*t)/2)*2':h='trunc(ih*(1+0.11*t)/2)*2':eval=frame,crop=1080:1920"
    for i in range(10):
        c = f"/tmp/c_{i}.mp4"; ins.extend(["-i", c]); dt = max(0.8, cuts[i + 1] - cuts[i]); sp = dt / max(0.5, dur_of(c))
        fx = ",colorbalance=rm=0.12:gm=-0.04:bm=-0.04,fade=t=in:st=0:d=0.09:color=white" if i == 6 else (",fade=t=in:st=0:d=0.08:color=white" if i == 9 else (",colorbalance=rm=0.08:gm=-0.03:bm=-0.03" if i == 0 else (",colorbalance=bs=0.05:bm=0.04:rs=-0.03" if i % 2 == 0 else "")))
        fp.append(f"[{i}:v]setpts={sp:.4f}*PTS,framerate=fps=30,{mvs.get(i, d_mv)},trim=duration={dt:.3f},setpts=PTS-STARTPTS{fx}[v{i}]"); cats.append(f"[v{i}]")
    f1, rs, tw = int(cuts[4] * 1000), int(cuts[5] * 1000), int(cuts[6] * 1000)
    fp.extend([
        "".join(cats) + "concat=n=10:v=1:a=0,unsharp=5:5:0.75:5:5:0.0,eq=contrast=1.08:saturation=1.18,vignette=angle=PI/5,noise=alls=3:allf=t+u,ass=/tmp/subs.ass,format=yuv420p[vout]",
        "[10:a]aresample=44100,aformat=channel_layouts=stereo,equalizer=f=120:width_type=q:width=1.0:g=3,equalizer=f=3200:width_type=q:width=1.2:g=3.5,acompressor=threshold=0.126:ratio=3.5:attack=5:release=60:makeup=1.5,dynaudnorm,volume=1.16,asplit=2[va][sc]",
        f"anoisesrc=c=brown:a=0.045:r=44100:d={dur:.2f},lowpass=f=100,aformat=channel_layouts=stereo[dr]",
        f"aevalsrc='0.032*sin(2*PI*55*t)+0.022*sin(2*PI*82.4*t)+0.012*sin(2*PI*116.5*t)':s=44100:d={dur:.2f},lowpass=f=180,aformat=channel_layouts=stereo[om]",
        f"aevalsrc='if(lt(mod(t,0.5),0.04),0.045*sin(2*PI*1100*t)*exp(-60*mod(t,0.5)),0)':s=44100:d={dur:.2f},aformat=channel_layouts=stereo[tk]",
        f"aevalsrc='0.18*sin(2*PI*60*t)*exp(-mod(t,0.8)*12)*lt(mod(t,0.8),0.25)+0.15*sin(2*PI*50*t)*exp(-mod(t+0.65,0.8)*12)*lt(mod(t+0.65,0.8),0.25)':s=44100:d={dur:.2f},aformat=channel_layouts=stereo[hb]",
        "[dr][om][tk][hb]amix=inputs=4:duration=first:normalize=0[bed];[bed][sc]sidechaincompress=threshold=0.04:ratio=5:attack=10:release=180[bg_duck]",
        "aevalsrc='0.28*sin(2*PI*if(lt(t,0.5),130-100*t,30)*t)*exp(-4.5*t)':s=44100:d=0.8,aformat=channel_layouts=stereo[hk]",
        f"aevalsrc='0.14*sin(2*PI*(55+180*t)*t)*t':s=44100:d=1.4,aformat=channel_layouts=stereo,adelay={rs}|{rs}[rs]",
        f"aevalsrc='0.36*sin(2*PI*if(lt(t,0.8),140-110*t,30)*t)*exp(-3.5*t)':s=44100:d=1.4,aformat=channel_layouts=stereo,adelay={tw}|{tw}[tw]",
        f"aevalsrc='0.045*sin(2*PI*2800*t)*exp(-2.8*t)':s=44100:d=1.2,aformat=channel_layouts=stereo,adelay={tw}|{tw}[ng]",
        f"aevalsrc='0.22*sin(2*PI*2600*t)*exp(-95*t)+0.16*sin(2*PI*4100*t)*exp(-140*t)':s=44100:d=0.12,aformat=channel_layouts=stereo,adelay={f1}|{f1}[fl1]",
        f"aevalsrc='0.22*sin(2*PI*2600*t)*exp(-95*t)+0.16*sin(2*PI*4100*t)*exp(-140*t)':s=44100:d=0.12,aformat=channel_layouts=stereo,adelay={tw}|{tw}[fl2]",
        *[f"anoisesrc=c=pink:a=0.14:r=44100:d=0.18,bandpass=f=900:t=h:w=700,afade=t=in:d=0.05,afade=t=out:st=0.07:d=0.11,aformat=channel_layouts=stereo,adelay={int(cuts[c]*1000)}|{int(cuts[c]*1000)}[wh{k}]" for k, c in enumerate((1, 3, 6, 8), 1)],
        f"[va][bg_duck][hk][rs][tw][ng][fl1][fl2][wh1][wh2][wh3][wh4]amix=inputs=12:duration=first:normalize=0,alimiter=limit=0.95:level=0,afade=t=in:d=0.10,afade=t=out:st={max(0.5,dur-0.20):.2f}:d=0.20[aout]",
    ])
    P("/tmp/fc.txt").write_text(";".join(fp))
    res = subprocess.run(["ffmpeg", "-y"] + ins + ["-i", "/tmp/voice.wav", "-filter_complex_script", "/tmp/fc.txt", "-map", "[vout]", "-map", "[aout]", "-t", f"{dur:.3f}", "-c:v", "libx264", "-preset", "fast", "-crf", "20", "-c:a", "aac", "-b:a", "192k", "-movflags", "+faststart", f"{OUT}/final_output.mp4"], capture_output=True, text=True)
    if res.returncode: print(res.stderr[:1200], res.stderr[-1200:]); raise RuntimeError("Stage 4 failed")
    out_p = f"{OUT}/final_output.mp4"
    if os.path.getsize(out_p) < 100000 or not (14.0 <= dur_of(out_p) <= 15.95): raise RuntimeError("Output invalid")
