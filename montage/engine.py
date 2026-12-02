"""render — рушій монтажу стрімів: EDL -> шматки -> відео (ffmpeg select) + звук (numpy).

python -m montage render <робоча_тека> <edl.json> <тека_результату> [--plan] [--reuse]

EDL (json):
  {"items":   [{"a": "68:42", "b": "68:52.3", "frame": "full", "tight": 0.5, "tag": null}, ...],
   "censor":  [[t0, t1, "mute" | "bleep" | "cut"], ...],
   "chapters":[{"title": "Туман", "src": "84:43.9"}]}
Час у EDL — це час ВИХІДНОГО стріму (секунди або 'хв:сс').
  frame — назва кадрування з project.json → "frames" ("full" — весь кадр).
  tight — паузи між словами, довші за стільки секунд, стискаються; null — шматок іде як є.
  tag "cold" — холодний старт (ставиться першим, може бути з будь-якого місця стріму).
"""
import math, os, subprocess, sys, wave
from concurrent.futures import ThreadPoolExecutor
import numpy as np
from .common import UTF, Project, die, hwaccel, jobs, load, run, save, sec, tool, vcodec_args

SR = 48000


def tighten(a, b, words, gap, pre=0.10, post=0.22, hold=0.30):
    """Залишає мовлення в [a, b]; паузи, довші за gap, стискає до hold."""
    ws = [w for w in words if w[1] > a and w[0] < b]
    if not ws:
        return [(a, b)]
    iv = []
    for s, e, _ in ws:
        s, e = max(a, s - pre), min(b, e + post)
        if iv and s - iv[-1][1] <= gap:
            iv[-1][1] = max(iv[-1][1], e)
        else:
            if iv:  # трохи «повітря» після попереднього шматка
                iv[-1][1] = min(iv[-1][1] + hold / 2, s)
                s = max(s - hold / 2, iv[-1][1])
            iv.append([s, e])
    iv[0][0] = a if iv[0][0] - a < 0.6 else iv[0][0]
    iv[-1][1] = b if b - iv[-1][1] < 0.6 else iv[-1][1]
    return [tuple(x) for x in iv]


def subtract(iv, cuts):
    res = []
    for s, e in iv:
        pieces = [(s, e)]
        for c0, c1 in cuts:
            nxt = []
            for p0, p1 in pieces:
                if c1 <= p0 or c0 >= p1:
                    nxt.append((p0, p1))
                else:
                    if c0 > p0: nxt.append((p0, c0))
                    if c1 < p1: nxt.append((c1, p1))
            pieces = nxt
        res += pieces
    return res


def normalize(edl):
    """Таймкоди-рядки -> секунди."""
    for it in edl["items"]:
        it["a"], it["b"] = sec(it["a"]), sec(it["b"])
    edl["censor"] = [[sec(c[0]), sec(c[1]), c[2]] for c in edl.get("censor", [])]
    for ch in edl.get("chapters", []):
        ch["src"] = sec(ch["src"])
    return edl


def plan(edl, words, fps):
    """EDL -> шматки [початок, кінець, кадрування, номер_item, час_у_результаті]."""
    snap = lambda t: round(t * fps) / fps
    cuts = [(c[0], c[1]) for c in edl.get("censor", []) if c[2] == "cut"]
    segs = []
    for i, it in enumerate(edl["items"]):
        a, b = it["a"], it["b"]
        iv = tighten(a, b, words, it["tight"]) if it.get("tight") else [(a, b)]
        for s, e in subtract(iv, cuts):
            s, e = snap(s), snap(e)
            if e - s >= 2 / fps:
                segs.append([s, e, it.get("frame", "full"), i])
    t = 0.0
    for sg in segs:
        sg.append(t)
        t += sg[1] - sg[0]
    return segs, t


# ---------- кадрування ----------
def frame_filter(prj, name, inp, outl):
    """project.json → "frames": {"react": {"crop": [w, h, x, y]},
                                 "chat":  {"focus": [x, y, w, h], "zoom": 2.45}}
    crop — вирізає область і розтягує на весь кадр; focus — область крупно на розмитому фоні."""
    W, H = prj.width, prj.height
    if name == "full":
        return f"[{inp}]null[{outl}]"
    fr = prj.cfg.get("frames", {}).get(name)
    if not fr:
        die(f"кадрування «{name}» не описане в project.json → frames")
    if "focus" in fr:
        x, y, w, h = fr["focus"]
        k = fr.get("zoom", 1.5)
        sw, sh = int(w * k) // 2 * 2, int(h * k) // 2 * 2
        return (f"[{inp}]split[{outl}b][{outl}f];"
                f"[{outl}b]scale={W // 4}:{H // 4},gblur=sigma=12,eq=brightness=-0.12:saturation=0.9,scale={W}:{H}[{outl}bg];"
                f"[{outl}f]crop={w}:{h}:{x}:{y},scale={sw}:{sh}:flags=lanczos[{outl}fg];"
                f"[{outl}bg][{outl}fg]overlay=(W-w)/2:(H-h)/2[{outl}]")
    w, h, x, y = fr["crop"]
    return f"[{inp}]crop={w}:{h}:{x}:{y},scale={W}:{H}:flags=lanczos[{outl}]"


def render_video(prj, segs, out_path):
    """Один прохід ffmpeg: select лишає потрібні кадри, кадрування накладаються через overlay+enable."""
    fps = prj.fps
    base_t = max(0, math.floor(segs[0][0]) - 2)
    end_t = math.ceil(segs[-1][1]) + 2
    sel = "+".join(f"between(t,{s - base_t:.4f},{e - base_t - 0.5 / fps:.4f})" for s, e, *_ in segs)
    used = sorted({f for _, _, f, _, _ in segs})
    fc = [f"[0:v]select='{sel}',setpts=N/{fps}/TB[v0]"]
    if used == ["full"]:
        fc.append("[v0]null[vpre]")
    else:
        fc.append(f"[v0]split={len(used)}" + "".join(f"[s{k}]" for k in range(len(used))))
        for k, f in enumerate(used):
            fc.append(frame_filter(prj, f, f"s{k}", f"p{k}"))
        base = used.index("full") if "full" in used else 0
        cur = f"p{base}"
        for k, f in enumerate(used):
            if k == base:
                continue
            en = "+".join(f"between(t,{o:.4f},{o + (e - s) - 0.5 / fps:.4f})" for s, e, ff, _, o in segs if ff == f)
            fc.append(f"[{cur}][p{k}]overlay=0:0:enable='{en}'[o{k}]")
            cur = f"o{k}"
        fc.append(f"[{cur}]null[vpre]")
    nfr = sum(round((e - s) * fps) for s, e, *_ in segs)
    fc.append("[vpre]tpad=stop_mode=clone:stop=120[vout]")
    script = out_path + ".fc.txt"
    with open(script, "w", **UTF) as f:
        f.write(";\n".join(fc))
    run([tool("ffmpeg"), "-v", "error", "-y", *hwaccel(), "-ss", str(base_t), "-to", str(end_t),
         "-i", prj.sources[0]["path"], "-/filter_complex", script, "-map", "[vout]", "-an",
         "-r", str(fps), "-frames:v", str(nfr), *vcodec_args(), out_path])


# ---------- звук ----------
def audio48(prj):
    """Звук стріму як сирий PCM 48 кГц стерео (читається шматками, без завантаження в пам'ять)."""
    pcm = prj.p("audio48.pcm")
    if not os.path.exists(pcm):
        print("готую звук 48 кГц…", flush=True)
        run([tool("ffmpeg"), "-v", "error", "-y", "-i", prj.sources[0]["path"], "-vn", "-ac", "2", "-ar", str(SR),
             "-f", "s16le", pcm + ".tmp"])
        os.replace(pcm + ".tmp", pcm)
    return np.memmap(pcm, dtype=np.int16, mode="r").reshape(-1, 2)


def render_audio(prj, segs, edl, out_wav, xf=0.006):
    A = audio48(prj)
    n = int(round(sum(e - s for s, e, *_ in segs) * SR))
    res = np.zeros((n + SR, 2), np.float32)
    k = int(xf * SR)
    ramp = np.linspace(0, 1, k, dtype=np.float32)[:, None]
    for s, e, f, i, o in segs:
        a0, a1 = int(round(s * SR)), int(round(e * SR))
        chunk = A[a0:a1].astype(np.float32) / 32768
        if len(chunk) > 2 * k:  # мікрофейд на кожній склейці, щоб не клацало
            chunk[:k] *= ramp
            chunk[-k:] *= ramp[::-1]
        p = int(round(o * SR))
        res[p:p + len(chunk)] += chunk
    res = res[:n]
    for c0, c1, mode in edl.get("censor", []):  # mute / bleep (cut уже враховано в plan)
        if mode == "cut":
            continue
        for s_, e_, f_, i_, oo in segs:
            if not (s_ <= c0 < e_):
                continue
            o0 = oo + c0 - s_
            p0, p1 = int(o0 * SR), int(min(o0 + c1 - c0, oo + e_ - s_) * SR)
            if p1 - p0 < int(0.03 * SR):
                continue
            m = int(0.012 * SR)
            env = np.ones(p1 - p0, np.float32)
            FLOOR = 0.025  # ≈ −32 дБ: не провал у повну тишу, звучить природніше
            env[:m] = np.linspace(1, FLOOR, m); env[-m:] = np.linspace(FLOOR, 1, m); env[m:-m] = FLOOR
            res[p0:p1] *= env[:, None]
            if mode == "bleep":
                t = np.arange(p1 - p0) / SR
                tone = 0.18 * np.sin(2 * np.pi * 1000 * t).astype(np.float32) * (1 - env)
                res[p0:p1] += tone[:, None]
    pcm = (np.clip(res, -1, 1) * 32767).astype(np.int16)
    w = wave.open(out_wav, "w"); w.setnchannels(2); w.setsampwidth(2); w.setframerate(SR)
    w.writeframes(pcm.tobytes()); w.close()


def mux(video, wav, dst, af="loudnorm=I=-14:TP=-1.5:LRA=9"):
    """Зводить відео й звук; гучність вирівнюється до −14 LUFS (норма YouTube)."""
    run([tool("ffmpeg"), "-v", "error", "-y", "-i", video, "-i", wav, "-map", "0:v", "-map", "1:a",
         "-c:v", "copy", "-af", af, "-c:a", "aac", "-b:a", "256k", "-ar", "48000", "-movflags", "+faststart", dst])


def main(argv):
    pos = [a for a in argv if not a.startswith("--")]
    if len(pos) < 3:
        die("приклад: python -m montage render work/stream1 work/stream1/edl.json work/stream1/out")
    prj = Project(pos[0])
    if len(prj.sources) != 1:
        die("рушій стрімів працює з одним вихідним файлом")
    edl = normalize(load(pos[1]))
    outdir = os.path.abspath(pos[2])
    os.makedirs(outdir, exist_ok=True)
    segs, total = plan(edl, prj.words(), prj.fps)
    if not segs:
        die("у EDL немає жодного шматка")
    save(os.path.join(outdir, "segs.json"), segs)
    save(os.path.join(outdir, "edl.json"), edl, indent=1)
    print(f"шматків {len(segs)}, тривалість {total / 60:.2f} хв")
    if "--plan" in argv:
        return
    render_audio(prj, segs, edl, os.path.join(outdir, "audio.wav"))
    print("звук готовий", flush=True)
    # частини з монотонним часом: холодний старт і далекі стрибки рендеряться окремо
    parts, cur = [], [segs[0]]
    for sg in segs[1:]:
        if sg[0] < cur[-1][1] or sg[0] - cur[-1][1] > 45:
            parts.append(cur); cur = [sg]
        else:
            cur.append(sg)
    parts.append(cur)
    todo, names = [], []
    for k, part in enumerate(parts):
        o0 = part[0][4]
        loc = [[s, e, f, i, o - o0] for s, e, f, i, o in part]
        name = os.path.join(outdir, f"part{k:02d}.mp4")
        names.append(name)
        if not (os.path.exists(name) and "--reuse" in argv):
            todo.append((loc, name))
    print(f"частин {len(parts)}, рендерю {len(todo)}", flush=True)
    with ThreadPoolExecutor(jobs()) as ex:
        list(ex.map(lambda j: render_video(prj, j[0], j[1]), todo))
    video = os.path.join(outdir, "video.mp4")
    with open(os.path.join(outdir, "concat.txt"), "w", **UTF) as f:
        f.write("".join(f"file '{os.path.basename(n)}'\n" for n in names))
    run([tool("ffmpeg"), "-v", "error", "-y", "-f", "concat", "-safe", "0", "-i", "concat.txt",
         "-c", "copy", "video.mp4"], cwd=outdir)
    mux(video, os.path.join(outdir, "audio.wav"), os.path.join(outdir, "final.mp4"))
    print("готово:", os.path.join(outdir, "final.mp4"))


if __name__ == "__main__":
    main(sys.argv[1:])
