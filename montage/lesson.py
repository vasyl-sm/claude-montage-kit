"""lesson — монтаж запису екрана (урок, туторіал, подкаст): вирізки + прискорення пауз.

python -m montage lesson <робоча_тека> <lesson.json> plan|render

lesson.json:
  {"out": "D:/Video/Урок 3.mp4",
   "cuts":        [["A0:01.9", "A0:06.95", "службова репліка"], ["B12:11.4", "B14:19.4", "невдалі дублі"]],
   "no_speed":    [["B8:28", "B9:40"]],            // тут паузи не прискорюємо (на екрані з'являється результат)
   "force_speed": [["B25:22.3", "B25:31.8", 8, 0]],  // примусово: швидкість і гучність (0 — без звуку)
   "seq":         [],                                // необов'язково: свій порядок шматків [[a, b], ...]
   "pause_min": 1.2, "pause_speed": 4, "long_pause": 6, "long_speed": 8, "pause_vol": 0.6, "bitrate": "9M"}

Таймкоди — час у вихідному файлі; літера A/B/C — який це файл, якщо їх кілька.
Мовлення ніколи не прискорюється: тільки паузи, з запасом 0,25 с від слів.
Шматки кешуються в <робоча_тека>/segs/, тож повторний рендер після правки швидкий.
"""
import os, sys
from .common import UTF, Project, die, load, run, save, tool, vcodec_args


def plan(prj, cfg):
    T = prj.t
    DUR = prj.total
    cuts = sorted((T(c[0]), DUR if c[1] in ("end", "кінець") else T(c[1])) for c in cfg.get("cuts", []))
    no_speed = [(T(a), T(b)) for a, b in cfg.get("no_speed", [])]
    force = [(T(f[0]), T(f[1]), float(f[2]), float(f[3]) if len(f) > 3 else 0.6) for f in cfg.get("force_speed", [])]
    seq = [(T(a), T(b)) for a, b in cfg.get("seq", [])]
    pmin, psp = cfg.get("pause_min", 1.2), cfg.get("pause_speed", 4.0)
    lmin, lsp, pvol = cfg.get("long_pause", 6.0), cfg.get("long_speed", 8.0), cfg.get("pause_vol", 0.6)

    keep, t = [], 0.0
    for a, b in cuts:
        if a > t:
            keep.append((t, a))
        t = max(t, b)
    if t < DUR:
        keep.append((t, DUR))
    for off in prj.offsets[1:]:  # шматок не може перетинати стик файлів
        keep = [p for a, b in keep for p in ([(a, off), (off, b)] if a < off < b else [(a, b)])]
    if seq:
        keep = [(max(a, ka), min(b, kb)) for a, b in seq for ka, kb in keep if min(b, kb) - max(a, ka) > 0.05]

    zones = []
    for s, e, d in prj.gaps():
        if d < pmin:
            continue
        s2, e2 = s + 0.25, e - 0.25
        if any(a < e2 and s2 < b for a, b in no_speed):
            continue
        if any(a < e2 and s2 < b for a, b, _, _ in force):
            continue
        zones.append((s2, e2, float(lsp) if e2 - s2 > lmin else float(psp), pvol))
    zones += force
    zones.sort()

    segs = []
    for ka, kb in keep:
        t = ka
        for za, zb, sp, vol in zones:
            za, zb = max(za, ka), min(zb, kb)
            if zb - za < 0.3 or za < t:
                continue
            if za > t:
                segs.append((t, za, 1.0, 1.0))
            segs.append((za, zb, sp, vol))
            t = zb
        if kb > t:
            segs.append((t, kb, 1.0, 1.0))
    segs = [s for s in segs if s[1] - s[0] > 0.05]
    out_t, edl = 0.0, []
    for a, b, sp, vol in segs:
        edl.append(dict(src_a=round(a, 2), src_b=round(b, 2), speed=sp, vol=vol, out_a=round(out_t, 2)))
        out_t += (b - a) / sp
    return edl, out_t


def atempo(sp):
    f, s = [], sp
    while s > 2.0:
        f.append("atempo=2.0"); s /= 2.0
    f.append(f"atempo={s:.4f}")
    return ",".join(f)


def render(prj, cfg, edl):
    segdir = prj.p("segs")
    os.makedirs(segdir, exist_ok=True)
    fps = cfg.get("fps", min(prj.fps, 30))
    names = []
    for i, e in enumerate(edl):
        a, b, sp, vol = e["src_a"], e["src_b"], e["speed"], e["vol"]
        name = f"{a:.2f}_{b:.2f}_{sp}.mov"
        names.append(name)
        fn = os.path.join(segdir, name)
        if os.path.exists(fn):
            continue
        _, src, la = prj.locate(a + 0.005)
        la, lb = la - 0.005, la - 0.005 + (b - a)
        d = (b - a) / sp
        fade = min(0.02, d / 4)
        fc = [f"[0:v]setpts=PTS/{sp},fps={fps},format=yuv420p[vo]",
              # apad+atrim: звук рівно такої довжини, як шматок, навіть якщо в записі є дірка
              f"[0:a]{atempo(sp)},volume={vol},apad,atrim=0:{d:.4f},afade=t=in:d={fade:.3f},"
              f"afade=t=out:st={max(0, d - fade):.3f}:d={fade:.3f}[ao]"]
        tmp = fn + ".tmp.mov"  # обірваний рендер не лишає битого шматка в кеші
        run([tool("ffmpeg"), "-v", "error", "-y", "-ss", f"{la:.3f}", "-to", f"{lb:.3f}", "-i", src,
             "-filter_complex", ";".join(fc), "-map", "[vo]", "-map", "[ao]",
             *vcodec_args(cfg.get("bitrate", "9M")), "-c:a", "pcm_s16le", "-ar", "48000", "-ac", "2", tmp])
        os.replace(tmp, fn)
        print(f"{i + 1}/{len(edl)}", flush=True)
    with open(os.path.join(segdir, "list.txt"), "w", **UTF) as f:
        f.write("\n".join(f"file '{n}'" for n in names))
    dst = os.path.abspath(os.path.expanduser(cfg.get("out") or prj.p("final.mp4")))
    os.makedirs(os.path.dirname(dst), exist_ok=True)
    run([tool("ffmpeg"), "-v", "error", "-y", "-f", "concat", "-safe", "0", "-i", "list.txt",
         "-c:v", "copy", "-c:a", "aac", "-b:a", "192k", "-movflags", "+faststart", dst], cwd=segdir)
    print("готово:", dst)


def main(argv):
    if len(argv) < 2:
        die("приклад: python -m montage lesson work/lesson3 work/lesson3/lesson.json plan")
    prj = Project(argv[0])
    cfg = load(argv[1])
    edl, total = plan(prj, cfg)
    save(prj.p("edl.json"), edl, indent=0)
    print(f"шматків {len(edl)}, вийде {total / 60:.1f} хв (було {prj.total / 60:.1f})")
    if len(argv) > 2 and argv[2] == "render":
        render(prj, cfg, edl)


if __name__ == "__main__":
    main(sys.argv[1:])
