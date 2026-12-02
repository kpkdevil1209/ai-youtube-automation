import os, re, gc, json, subprocess
from pathlib import Path

P, OUT = Path, "/kaggle/working"
MASCOT = "adult 30yo smooth bald hairless man waist-up wearing plain dark grey t-shirt"
STYLE = "Realistic 3D medical animation, translucent human anatomy, clean studio lighting, no cartoon monsters or deformed limbs"
POWER_RE = re.compile(r"^(DEAD|DIE|DEATH|KILL|CRUSH|SNAP|MELT|EXPLODE|BURN|TRAP|TRAPPED|NEVER|INSTANT|FOREVER|HOLE|CHOKE|SUFFOCATE|TOXIC|FATAL|SHOCK|BLIND|BURST|PRESSURE|MAGNET|MAGNETS|COLLAPSE|FREEZE|BOIL|VAULT|POP|SNEEZE|PANIC|SCREAM)$")
ANAT_RE = re.compile(r"^(HEART|BLOOD|CELL|CELLS|VEIN|VEINS|ARTERY|BRAIN|NEURON|NEURONS|EAR|EARDRUM|STOMACH|ACID|LUNG|LUNGS|BONE|BONES|SPINE|SKULL|TEETH|NERVE|RIBCAGE|OXYGEN|MUSCLE)$")
ORGANS = [
    (r"blood\s*cell|red\s*blood|bloodstream|vein|artery|vessel|oxygen", "microscopic realistic 3D medical animation inside human blood vessel showing red blood cells rushing through pulsing artery walls, zero face"),
    (r"heart|pulse|beat|chest|cardiac", "translucent human torso X-ray cutaway showing realistic glowing anatomical red heart pumping violently inside ribcage, pulsing vessels, zero face"),
    (r"brain|neuron|hallucinat|cortex|nerve|mind|memory|dizzy", "translucent human skull X-ray cutaway showing glowing brain cortex and electric neurons firing rapidly, realistic 3D medical animation, zero face"),
    (r"ear|eardrum|sound|ring|loud|decibel", "macro 3D medical cutaway inside human ear canal showing translucent vibrating eardrum membrane and cochlear hair cells under pressure, zero face"),
    (r"stomach|acid|swallow|digest|gut|magnet", "translucent adult abdomen X-ray cutaway showing realistic anatomical stomach, liquid acid, and digestive tract under red stress glow, zero face"),
    (r"lung|breath|air|choke|suffocat|throat|windpipe", "translucent chest X-ray cutaway showing realistic anatomical lungs expanding and collapsing violently inside ribcage, zero face"),
    (r"bone|spine|neck|shoulder|skull|joint|crack|snap|dislocat|muscle|tendon", "translucent 3D skeletal medical cutaway showing realistic anatomical bones, joints, and tendons straining under crimson stress glow, zero face"),
]

def sh(c, env=None): return subprocess.run(c, shell=isinstance(c, str), env=env, check=True)
def dur_of(f): return float(subprocess.check_output(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "default=noprint_wrappers=1:nokey=1", f]).decode().strip())
def fmt(s): return f"{int(s//3600)}:{int((s%3600)//60):02d}:{s%60:05.2f}"

def sw(t):
    out = []
    for w in t.split():
        cl = re.sub(r"[^A-Z]", "", w.upper())
        if POWER_RE.match(cl): out.append("{\\c&H0000D7FF&\\fscx118\\fscy118}" + w.upper() + "{\\c&H00FFFFFF&\\fscx108\\fscy108}")
        elif ANAT_RE.match(cl): out.append("{\\c&H00FFFF00&\\fscx114\\fscy114}" + w.upper() + "{\\c&H00FFFFFF&\\fscx108\\fscy108}")
        else: out.append(w.upper())
    return " ".join(out)

def stage3_render(sc, meta=None):
    sh(["pip", "install", "-q", "--no-warn-script-location", "diffusers>=0.32.0", "transformers>=4.44,<5", "accelerate", "safetensors", "peft>=0.13.0", "imageio[ffmpeg]"])
    import torch; from diffusers import StableDiffusionPipeline; from transformers import CLIPVisionModelWithProjection
    from huggingface_hub import hf_hub_download, list_repo_files, snapshot_download
    hf_hub_download("ByteDance/AnimateDiff-Lightning", "animatediff_lightning_8step_diffusers.safetensors"); base = "emilianJR/epiCRealism"
    try: snapshot_download(base)
    except Exception: base = "Lykon/dreamshaper-8"; snapshot_download(base)
    ref_p = StableDiffusionPipeline.from_pretrained(base, torch_dtype=torch.float16).to("cuda:0")
    ref_p(f"studio waist-up portrait of {MASCOT}, clean dark cyan studio background, {STYLE}, neutral serious face", negative_prompt="child, kid, baby, boy, toddler, teen, woman, hair, wig, stubble, beard, hat, glasses, smile, smiling, deformed limbs, detached legs, cartoon monster, text, watermark", height=768, width=512, num_inference_steps=20, guidance_scale=6.5, generator=torch.Generator("cuda:0").manual_seed(777)).images[0].save("/tmp/char_ref.png")
    del ref_p; gc.collect(); torch.cuda.empty_cache()
    try:
        CLIPVisionModelWithProjection.from_pretrained("h94/IP-Adapter", subfolder="models/image_encoder", torch_dtype=torch.float16)
        hf_hub_download("h94/IP-Adapter", "models/ip-adapter_sd15.safetensors"); ip_ok = True
    except Exception as e: print("IP prep skipped:", e); ip_ok = False
    beats = (meta or {}).get("beats", []); cuts = (meta or {}).get("cuts", [i * 3.0 for i in range(13)])
    prompts, negs, internals = [], [], []
    bad_base = "child, kid, baby, boy, toddler, teen, creature, monster, detached legs, floating legs, extra limbs, mutated hands, deformed anatomy, cartoon monster, 2d, blurry, text, watermark"
    for i, p in enumerate(sc["visual_prompts"][:12]):
        st = " ".join(b["w"] for b in beats if b["e"] >= cuts[i] - 0.35 and b["t"] <= cuts[i + 1] + 0.35) if beats else p
        org_desc = next((desc for pat, desc in ORGANS if re.search(pat, f"{st} {p}", re.I)), None)
        is_int = bool(org_desc) or (i in (3, 5, 7, 9) and re.search(r"x-?ray|inside|internal|cutaway|organ|cell|vein|artery", p, re.I))
        internals.append(is_int)
        if is_int:
            vis = org_desc or f"translucent human anatomy X-ray cutaway showing internal organs pulsing, {p}, zero face"
            prompts.append(f"{STYLE}, dark scientific medical backdrop, {vis}, no text")
            negs.append(f"{bad_base}, portrait, t-shirt, clothes, hair, smiling face")
        else:
            if re.search(r"scream|terrify|panic|burst|explode|crush|fatal|kill|dead|agony|violent|snap|tear|trap|choke", st, re.I) or i == 8:
                mood = "wide-eyed terrified panicked expression, gasping mouth, furrowed brow, sweat droplets"
            elif re.search(r"pain|pressure|hurt|swell|burn|ache|dizzy|ring|hallucinat|sweat|squeeze|danger|warning|strain", st, re.I):
                mood = "distressed worried grimace, clenched jaw, furrowed eyebrows, sweating forehead"
            elif re.search(r"strange|sudden|weird|silent|dark|inside|tiny|trigger|begin|wait|creep|what", st, re.I):
                mood = "suspicious alarmed expression, raised eyebrows, tense stare"
            elif i >= 10:
                mood = "hollow pale stunned shocked expression, exhausted tense face"
            else:
                mood = "calm serious neutral expression, adult male posture looking forward"
            prompts.append(f"{STYLE}, clean cyan-blue studio backdrop, {MASCOT}, {mood}, {p}, bald hairless head, zero smile, no text")
            negs.append(f"{bad_base}, hair, wig, stubble, beard, hat, smile, smiling, grin, smirk, happy, cheerful, laughing")
    P("/tmp/shot_meta.json").write_text(json.dumps({"prompts": prompts, "negs": negs, "internals": internals}))
    wan_id, hs, wan_ok, lora_p = "Wan-AI/Wan2.1-T2V-1.3B-Diffusers", [i for i, x in enumerate(internals) if x][:4], False, ""
    if hs:
        try:
            snapshot_download(wan_id); lr = "AlekseyCalvin/Wan1.3B_CausVid_LoRA_MisubiDiffusers_Conversion"; fs = [f for f in list_repo_files(lr) if f.endswith(".safetensors")]
            lora_p = hf_hub_download(lr, fs[0]) if fs else hf_hub_download("Kijai/WanVideo_comfy", "Wan21_CausVid_bidirect2_T2V_1_3B_lora_rank32.safetensors")
            from transformers import AutoTokenizer, UMT5EncoderModel
            tok, te = AutoTokenizer.from_pretrained(wan_id, subfolder="tokenizer"), UMT5EncoderModel.from_pretrained(wan_id, subfolder="text_encoder", torch_dtype=torch.bfloat16).to("cuda:0")
            with torch.no_grad(): embs = {i: te(**{k: v.to("cuda:0") for k, v in tok([prompts[i]], padding="max_length", max_length=226, truncation=True, return_tensors="pt").items()}).last_hidden_state.cpu() for i in hs}
            torch.save(embs, "/tmp/wan_embs.pt"); del tok, te; gc.collect(); torch.cuda.empty_cache(); wan_ok = True
        except Exception as e: print(f"Wan skipped: {e}")
    P("/tmp/wk.py").write_text("\n".join([
        "import os,sys,gc,json,torch", "from diffusers import AnimateDiffPipeline,MotionAdapter,EulerDiscreteScheduler", "from diffusers.utils import export_to_video,load_image",
        "from huggingface_hub import hf_hub_download; from safetensors.torch import load_file",
        "meta=json.load(open('/tmp/shot_meta.json')); prompts,negs,ints=meta['prompts'],meta['negs'],meta['internals']",
        "hs=[int(x) for x in sys.argv[1].split(',') if x]; ans=[int(x) for x in sys.argv[2].split(',') if x]",
        f"wan_ok,wan_id,lora_p,base,ip_ok={wan_ok!r},'{wan_id}','{lora_p}','{base}',{ip_ok!r}",
        "if wan_ok and hs:", "    try:", "        from diffusers import AutoencoderKLWan,WanPipeline,UniPCMultistepScheduler",
        "        embs=torch.load('/tmp/wan_embs.pt',map_location='cpu'); pipe=WanPipeline.from_pretrained(wan_id,vae=AutoencoderKLWan.from_pretrained(wan_id,subfolder='vae',torch_dtype=torch.float32),text_encoder=None,torch_dtype=torch.bfloat16)",
        "        pipe.scheduler=UniPCMultistepScheduler.from_config(pipe.scheduler.config,flow_shift=3.0); pipe.to('cuda')",
        "        if lora_p: pipe.load_lora_weights(lora_p); pipe.fuse_lora(lora_scale=1.0)", "        pipe.text_encoder=type('D',(),{'dtype':torch.bfloat16})()",
        "        for m in ('enable_vae_slicing','enable_vae_tiling'):", "            if hasattr(pipe,m): getattr(pipe,m)()",
        "        for i in hs:", "            with torch.inference_mode(): fr=pipe(prompt_embeds=embs[i].to('cuda'),height=640,width=368,num_frames=21,num_inference_steps=6,guidance_scale=1.0,generator=torch.Generator('cuda').manual_seed(777+i)).frames[0]",
        "            export_to_video(fr,f'/tmp/c_{i}.mp4',fps=10)", "        del pipe,embs; gc.collect(); torch.cuda.empty_cache()",
        "    except Exception as e: print('Wan fallback:',e); ans.extend(i for i in hs if not os.path.exists(f'/tmp/c_{i}.mp4')); gc.collect(); torch.cuda.empty_cache()",
        "elif hs: ans.extend(hs)",
        "if ans:", "    ad=MotionAdapter().to('cuda',torch.float16); ad.load_state_dict(load_file(hf_hub_download('ByteDance/AnimateDiff-Lightning','animatediff_lightning_8step_diffusers.safetensors'),device='cuda'))",
        "    pipe=AnimateDiffPipeline.from_pretrained(base,motion_adapter=ad,torch_dtype=torch.float16); pipe.scheduler=EulerDiscreteScheduler.from_config(pipe.scheduler.config,timestep_spacing='trailing',beta_schedule='linear'); pipe.to('cuda')",
        "    ref_img=None", "    if ip_ok:", "        try:", "            from transformers import CLIPVisionModelWithProjection",
        "            enc=CLIPVisionModelWithProjection.from_pretrained('h94/IP-Adapter',subfolder='models/image_encoder',torch_dtype=torch.float16).to('cuda')",
        "            pipe.load_ip_adapter('h94/IP-Adapter',subfolder='models',weight_name='ip-adapter_sd15.safetensors',image_encoder=enc); ref_img=load_image('/tmp/char_ref.png')",
        "        except Exception as e: print('IP load err:',e); ip_ok=False",
        "    if hasattr(pipe,'enable_vae_slicing'): pipe.enable_vae_slicing()",
        "    for i in sorted(set(ans)):", "        kw=dict(prompt=prompts[i],negative_prompt=negs[i],height=768,width=448,num_frames=16,num_inference_steps=8,guidance_scale=1.5,generator=torch.Generator('cuda').manual_seed(777+i))",
        "        if ip_ok and ref_img is not None: pipe.set_ip_adapter_scale(0.0 if ints[i] else 0.62); kw['ip_adapter_image']=ref_img",
        "        with torch.inference_mode(): fr=pipe(**kw).frames[0]",
        "        export_to_video(fr,f'/tmp/c_{i}.mp4',fps=10)",
    ]))
    ans_all = [i for i in range(12) if i not in hs]
    if len(subprocess.check_output(["nvidia-smi", "-L"]).decode().splitlines()) >= 2:
        with open("/tmp/w0.log", "w") as l0, open("/tmp/w1.log", "w") as l1:
            p0 = subprocess.Popen(["python", "/tmp/wk.py", ",".join(map(str, hs[0::2])), ",".join(map(str, ans_all[0::2]))], env={**os.environ, "CUDA_VISIBLE_DEVICES": "0"}, stdout=l0, stderr=l0)
            p1 = subprocess.Popen(["python", "/tmp/wk.py", ",".join(map(str, hs[1::2])), ",".join(map(str, ans_all[1::2]))], env={**os.environ, "CUDA_VISIBLE_DEVICES": "1"}, stdout=l1, stderr=l1)
            rc0, rc1 = p0.wait(), p1.wait()
        if rc0 or rc1: print("=== W0 ===", *open("/tmp/w0.log").readlines()[-35:], "=== W1 ===", *open("/tmp/w1.log").readlines()[-35:]); raise RuntimeError("GPU worker failed")
    else: sh(["python", "/tmp/wk.py", ",".join(map(str, hs)), ",".join(map(str, ans_all))], env={**os.environ, "CUDA_VISIBLE_DEVICES": "0"})
    for i in range(12):
        if not os.path.exists(f"/tmp/c_{i}.mp4"): raise RuntimeError(f"Missing clip {i}")

def match_beat_ms(beats, pat, default_s, dur, pad=2.2):
    for b in beats:
        if re.search(pat, b["w"], re.I): return int(max(0.2, min(dur - pad, b["t"])) * 1000)
    return int(max(0.2, min(dur - pad, default_s)) * 1000)

def stage4_assemble(sc, meta):
    dur, cuts, beats = meta["dur"], meta["cuts"], meta["beats"]
    ints = json.loads(P("/tmp/shot_meta.json").read_text())["internals"] if P("/tmp/shot_meta.json").exists() else [False] * 12
    P("/tmp/subs.ass").write_text("\n".join([
        "[Script Info]", "ScriptType: v4.00+", "PlayResX: 1080", "PlayResY: 1920", "[V4+ Styles]",
        "Format: Name,Fontname,Fontsize,PrimaryColour,OutlineColour,BackColour,Bold,BorderStyle,Outline,Shadow,Alignment,MarginL,MarginR,MarginV,Encoding",
        "Style: Pop,DejaVu Sans,74,&H00FFFFFF,&H00000000,&H80000000,-1,1,6,3,2,40,40,420,1",
        "Style: Hook,DejaVu Sans,56,&H00FFFFFF,&H000000CC,&H99000000,-1,3,7,0,8,50,50,240,1",
        "[Events]", "Format: Layer,Start,End,Style,Name,MarginL,MarginR,MarginV,Effect,Text", f"Dialogue: 1,0:00:00.00,0:00:03.20,Hook,,0,0,0,,{sc['hook']}",
    ] + [f"Dialogue: 0,{fmt(b['t'])},{fmt(b['e'])},Pop,,0,0,0,,{{\\fscx92\\fscy92\\t(0,85,\\fscx108\\fscy108)}}{sw(re.sub(r'[{}]', '', b['w']))}" for b in beats]))
    ins, fp, cats = [], [], []
    p_r = "scale=1188:2112:force_original_aspect_ratio=increase,crop=1188:2112,crop=1080:1920:x='min(t*34,iw-1080)':y='(ih-1920)/2'"
    p_l = "scale=1188:2112:force_original_aspect_ratio=increase,crop=1188:2112,crop=1080:1920:x='max(0,iw-1080-t*34)':y='(ih-1920)/2'"
    shk = "scale=1140:2026:force_original_aspect_ratio=increase,crop=1140:2026,crop=1080:1920:x='(iw-1080)/2+sin(t*26)*12':y='(ih-1920)/2+cos(t*21)*9'"
    z_o = "scale=1080:1920:force_original_aspect_ratio=increase,crop=1080:1920,scale=w='trunc(iw*max(1.01,1.14-0.04*t)/2)*2':h='trunc(ih*max(1.01,1.14-0.04*t)/2)*2':eval=frame,crop=1080:1920"
    z_i = "scale=1080:1920:force_original_aspect_ratio=increase,crop=1080:1920,scale=w='trunc(iw*(1+0.07*t)/2)*2':h='trunc(ih*(1+0.07*t)/2)*2':eval=frame,crop=1080:1920"
    z_dive = "scale=1080:1920:force_original_aspect_ratio=increase,crop=1080:1920,scale=w='trunc(iw*(1+0.09*t)/2)*2':h='trunc(ih*(1+0.09*t)/2)*2':eval=frame,crop=1080:1920"
    seq = [z_i, z_o, p_r, p_l, shk, z_o, p_r, z_i, shk, p_l, z_o, z_i]
    for i in range(12):
        c = f"/tmp/c_{i}.mp4"; ins.extend(["-i", c]); dt = max(0.8, cuts[i + 1] - cuts[i]); sp = dt / max(0.5, dur_of(c))
        mv = z_dive if (i > 0 and ints[i] and not ints[i - 1]) else seq[i]
        fx = ",colorbalance=rm=0.12:gm=-0.04:bm=-0.04,fade=t=in:st=0:d=0.09:color=white,format=rgba,rgbashift=rh=9:bh=-9:enable='between(t,0,0.25)',format=yuv420p" if i == 8 else (",fade=t=in:st=0:d=0.08:color=white" if i in (4, 11) else (",colorbalance=rm=0.08:gm=-0.03:bm=-0.03" if i == 0 else (",colorbalance=bs=0.05:bm=0.04:rs=-0.03" if ints[i] else "")))
        fp.append(f"[{i}:v]setpts={sp:.4f}*PTS,framerate=fps=30,{mv},trim=duration={dt:.3f},setpts=PTS-STARTPTS{fx}[v{i}]"); cats.append(f"[v{i}]")
    sl = sc["script"].lower()
    rg_a = 0.042 if re.search(r"ear|sound|silenc|brain|hallucinat|ring|loud|noise|dizzy|head", sl) else 0.015
    rg_ms = match_beat_ms(beats, r"ear|sound|silenc|brain|hallucinat|ring|loud|head|dizzy", cuts[4], dur)
    sn_ms = match_beat_ms(beats, r"snap|crack|bone|tear|burst|break|pop|crush|dislocat|magnet|pressure", cuts[6], dur, 0.5)
    liq_ms = match_beat_ms(beats, r"blood|flow|liquid|acid|vein|artery|stomach|flush|pump|sweat", cuts[3], dur, 2.9)
    t7, t8, mid = int(cuts[7] * 1000), int(cuts[8] * 1000), dur * 0.52
    pre8, mid_ms, d_hb2 = max(0.5, cuts[8] - 0.28), int(mid * 1000), max(1.0, dur - mid)
    fp.extend([
        "".join(cats) + "concat=n=12:v=1:a=0,unsharp=5:5:0.75:5:5:0.0,eq=contrast=1.08:saturation=1.18,vignette=angle=PI/5,noise=alls=3:allf=t+u,ass=/tmp/subs.ass,format=yuv420p[vout]",
        "[12:a]aresample=44100,aformat=channel_layouts=stereo,equalizer=f=120:width_type=q:width=1.0:g=3,equalizer=f=3200:width_type=q:width=1.2:g=3.5,acompressor=threshold=0.126:ratio=3.5:attack=5:release=60:makeup=1.5,dynaudnorm,volume=1.18,asplit=2[va][sc]",
        f"anoisesrc=c=brown:a=0.05:r=44100:d={dur:.2f},lowpass=f=100,aformat=channel_layouts=stereo[dr]",
        f"aevalsrc='0.032*sin(2*PI*55*t)+0.022*sin(2*PI*82.4*t)+0.014*sin(2*PI*116.5*t)':s=44100:d={dur:.2f},lowpass=f=180,aformat=channel_layouts=stereo[om]",
        f"aevalsrc='if(lt(mod(t,0.5),0.04),0.055*sin(2*PI*1100*t)*exp(-60*mod(t,0.5)),0)':s=44100:d={dur:.2f},aformat=channel_layouts=stereo[tk]",
        f"aevalsrc='0.34*sin(2*PI*58*t)*exp(-mod(t,0.9)*14)*lt(mod(t,0.9),0.22)+0.28*sin(2*PI*46*t)*exp(-mod(t+0.72,0.9)*14)*lt(mod(t+0.72,0.9),0.22)':s=44100:d={mid:.2f},lowpass=f=130,aformat=channel_layouts=stereo[hb1]",
        f"aevalsrc='0.44*sin(2*PI*62*t)*exp(-mod(t,0.48)*18)*lt(mod(t,0.48),0.18)+0.36*sin(2*PI*48*t)*exp(-mod(t+0.34,0.48)*18)*lt(mod(t+0.34,0.48),0.18)':s=44100:d={d_hb2:.2f},lowpass=f=135,aformat=channel_layouts=stereo,adelay={mid_ms}|{mid_ms}[hb2]",
        f"[dr][om][tk][hb1][hb2]amix=inputs=5:duration=first:normalize=0[bed];[bed][sc]sidechaincompress=threshold=0.06:ratio=3.0:attack=10:release=160,volume=enable='between(t,{pre8:.2f},{cuts[8]:.2f})':volume=0[bg_duck]",
        "aevalsrc='0.32*sin(2*PI*if(lt(t,0.5),130-100*t,30)*t)*exp(-4.5*t)':s=44100:d=0.8,aformat=channel_layouts=stereo[hk]",
        f"aevalsrc='0.16*sin(2*PI*(55+180*t)*t)*t':s=44100:d=1.6,aformat=channel_layouts=stereo,adelay={t7}|{t7}[rs]",
        f"aevalsrc='0.42*sin(2*PI*if(lt(t,0.8),140-110*t,30)*t)*exp(-3.5*t)':s=44100:d=1.4,aformat=channel_layouts=stereo,adelay={t8}|{t8}[tw]",
        f"anoisesrc=c=pink:a=0.26:r=44100:d=2.8,highpass=f=180,lowpass=f=750,afade=t=in:d=0.25,afade=t=out:st=2.2:d=0.6,aformat=channel_layouts=stereo,adelay={liq_ms}|{liq_ms}[liq]",
        f"anoisesrc=c=white:a=0.34:r=44100:d=0.14,highpass=f=1000,lowpass=f=4000,afade=t=out:st=0.02:d=0.12,aformat=channel_layouts=stereo,adelay={sn_ms}|{sn_ms}[sn1]",
        f"anoisesrc=c=white:a=0.38:r=44100:d=0.14,highpass=f=1000,lowpass=f=4000,afade=t=out:st=0.02:d=0.12,aformat=channel_layouts=stereo,adelay={t8}|{t8}[sn2]",
        f"aevalsrc='{rg_a}*sin(2*PI*3400*t)*sin(PI*min(t/2.2,1))':s=44100:d=2.2,aformat=channel_layouts=stereo,adelay={rg_ms}|{rg_ms}[rg]",
        *[f"anoisesrc=c=pink:a=0.26:r=44100:d=0.20,bandpass=f=850:t=h:w=900,afade=t=in:d=0.05,afade=t=out:st=0.08:d=0.12,aformat=channel_layouts=stereo,adelay={int(cuts[c]*1000)}|{int(cuts[c]*1000)}[wh{c}]" for c in range(1, 12)],
        f"[va][bg_duck][hk][rs][tw][liq][sn1][sn2][rg]{''.join(f'[wh{c}]' for c in range(1, 12))}amix=inputs=20:duration=first:normalize=0,alimiter=limit=0.95:level=0,afade=t=in:d=0.08,afade=t=out:st={max(0.5,dur-0.12):.2f}:d=0.12[aout]",
    ])
    P("/tmp/fc.txt").write_text(";".join(fp))
    res = subprocess.run(["ffmpeg", "-y"] + ins + ["-i", "/tmp/voice.wav", "-filter_complex_script", "/tmp/fc.txt", "-map", "[vout]", "-map", "[aout]", "-t", f"{dur:.3f}", "-c:v", "libx264", "-preset", "fast", "-crf", "20", "-c:a", "aac", "-b:a", "192k", "-movflags", "+faststart", f"{OUT}/final_output.mp4"], capture_output=True, text=True)
    if res.re
