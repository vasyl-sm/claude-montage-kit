"""prep — готує відео до монтажу: звук, паузи, кадри, транскрипція зі словами, гучність.

python -m montage prep <робоча_тека> <відео> [<відео2> ...] [--lang uk] [--every 5] [--no-frames] [--dtw]

Кілька файлів стають на одну шкалу часу один за одним (A, B, C…).
"""
import os, re, subprocess, sys, wave
import numpy as np
from .common import UTF, Project, die, load, out, probe, run, save, tool, model

HALLUCINATIONS = ("Дякую за перегляд!", "Субтитри зроблені спільнотою Amara.org", "Thanks for watching!",
                  "Спасибо за просмотр!", "Субтитры сделал DimaTorzok")


def hallucination(text):
    """Вигадки whisper на тиші й музиці: чергові фрази та зациклені повтори."""
    t = text.strip()
    return (t in HALLUCINATIONS or re.search(r"(\w{1,6}[-\s]?)\1{6,}", t) is not None
            or re.search(r"(.)\1{12,}", t) is not None)


def extract_audio16(srcs, dst):
    ff = [tool("ffmpeg"), "-v", "error", "-y"]
    if len(srcs) == 1:
        run(ff + ["-i", srcs[0], "-vn", "-ac", "1", "-ar", "16000", dst])
    else:
        ins = sum([["-i", s] for s in srcs], [])
        fc = "".join(f"[{i}:a]" for i in range(len(srcs))) + f"concat=n={len(srcs)}:v=0:a=1[o]"
        run(ff + ins + ["-filter_complex", fc, "-map", "[o]", "-ac", "1", "-ar", "16000", dst])


def find_gaps(wav, dst, noise="-38dB", d=0.35):
    """Паузи в мовленні: рядки «початок кінець тривалість» у секундах."""
    log = out([tool("ffmpeg"), "-hide_banner", "-i", wav, "-af", f"silencedetect=noise={noise}:d={d}",
               "-f", "null", "-"], stderr=True)
    s, n = None, 0
    with open(dst, "w", **UTF) as f:
        for l in log.splitlines():
            m = re.search(r"silence_start: ([\d.]+)", l)
            if m:
                s = float(m.group(1))
            m = re.search(r"silence_end: ([\d.]+) \| silence_duration: ([\d.]+)", l)
            if m and s is not None:
                f.write(f"{s:.2f} {float(m.group(1)):.2f} {float(m.group(2)):.2f}\n")
                s, n = None, n + 1
    return n


def frames(srcs, d, every):
    """Кадр раз на `every` секунд: frames/A_0001.jpg — це 0 с файлу A, A_0002 — `every` с і т.д."""
    os.makedirs(d, exist_ok=True)
    procs = [subprocess.Popen([tool("ffmpeg"), "-v", "error", "-y", "-i", s, "-vf", f"fps=1/{every},scale=756:-2",
                               "-q:v", "4", os.path.join(d, f"{chr(65 + i)}_%04d.jpg")]) for i, s in enumerate(srcs)]
    return procs


def whisper(workdir, wav, of, lang, dtw=False, extra=()):
    """Транскрипція whisper.cpp. -mc 0 -sns: без них whisper зациклюється на тиші й лайці."""
    cmd = [tool("whisper-cli"), "-m", model(), "-l", lang, "-t", str(min(8, os.cpu_count() or 4)),
           "-mc", "0", "-sns", "-osrt", "-ojf", "-of", of, "-f", wav, *extra]
    if dtw:  # точніші таймкоди слів; повільніше, бо вимикає flash attention
        cmd += ["-dtw", "large.v3.turbo", "-nfa"]
    with open(os.path.join(workdir, of + ".log"), "w", **UTF) as log:
        r = subprocess.run(cmd, cwd=workdir, stdout=log, stderr=subprocess.STDOUT)
    if r.returncode != 0 or not os.path.exists(os.path.join(workdir, of + ".json")):
        die(f"whisper не впорався, дивись {os.path.join(workdir, of + '.log')}")


def read_wav16(path):
    w = wave.open(path)
    sr = w.getframerate()
    a = np.frombuffer(w.readframes(w.getnframes()), dtype=np.int16).astype(np.float32) / 32768
    return a, sr


def build_words(transcript, wav):
    """transcript.json (whisper -ojf) -> [[початок, кінець, слово], ...] у секундах.

    Кінці слів уточнюються за енергією звуку (10 мс), бо whisper дає лише початки токенів.
    """
    d = load(transcript)
    a, sr = read_wav16(wav)
    hop = sr // 100
    n = len(a) // hop * hop
    e = np.sqrt(np.add.reduceat(a[:n] ** 2, np.arange(0, n, hop)) / hop)
    edb = 20 * np.log10(e + 1e-9)
    words = []
    for seg in d["transcription"]:
        if hallucination(seg["text"]):
            continue
        cur = None
        for tk in seg.get("tokens", []):
            txt = tk["text"]
            if txt.startswith("[_") or txt.startswith("<|"):
                continue
            t = tk.get("t_dtw", -1)
            t = t / 100 if t is not None and t >= 0 else tk["offsets"]["from"] / 1000
            if cur is None or txt.startswith(" "):
                if cur:
                    words.append(cur)
                cur = [t, t, txt.strip()]
            else:
                cur[2] += txt
            cur[1] = t
        if cur:
            words.append(cur)
    for i, wd in enumerate(words):
        nxt = words[i + 1][0] if i + 1 < len(words) else wd[0] + 0.7
        end = min(nxt, wd[0] + 0.9)
        k0, k1 = int(wd[0] * 100), int(end * 100)
        seg = edb[k0:k1]
        if len(seg) > 3:  # обрізаємо хвіст тиші
            loud = np.where(seg > seg.max() - 22)[0]
            if len(loud):
                end = min(end, (k0 + loud[-1] + 3) / 100)
        wd[1] = max(end, wd[0] + 0.08)
    return [w for w in words if w[2] and re.search(r"\w", w[2])]


def compact(transcript, dst, step=20):
    """Стислий текст для читання агентом: один рядок на кожні 20 с."""
    d = load(transcript)
    rows = {}
    for seg in d["transcription"]:
        if hallucination(seg["text"]):
            continue
        k = int(seg["offsets"]["from"] / 1000 // step)
        rows.setdefault(k, []).append(seg["text"].strip())
    with open(dst, "w", **UTF) as f:
        for k in sorted(rows):
            t = k * step
            f.write(f"[{t // 60:03d}:{t % 60:02d}] {' '.join(rows[k])}\n")


def rms(wav, dst, block=0.5):
    """Гучність кожних 0,5 с у дБ — щоб знаходити крики, сміх і тишу без перегляду."""
    a, sr = read_wav16(wav)
    b = int(sr * block)
    with open(dst, "w", **UTF) as f:
        for i in range(0, len(a), b):
            s = a[i:i + b]
            f.write(f"{20 * np.log10(np.sqrt(np.mean(s * s)) + 1e-9):.1f}\n")


def main(argv):
    opts = {"--lang": "uk", "--every": "5"}
    flags, pos, i = set(), [], 0
    while i < len(argv):
        if argv[i] in opts:
            opts[argv[i]] = argv[i + 1]
            i += 2
        elif argv[i].startswith("--"):
            flags.add(argv[i])
            i += 1
        else:
            pos.append(argv[i])
            i += 1
    if len(pos) < 2:
        die("приклад: python -m montage prep work/stream1 D:/Records/stream.mp4")
    workdir = os.path.abspath(os.path.expanduser(pos[0]))
    srcs = [os.path.abspath(os.path.expanduser(s)) for s in pos[1:]]
    for s in srcs:
        if not os.path.exists(s):
            die(f"немає файлу {s}")
    os.makedirs(workdir, exist_ok=True)
    info = [probe(s) for s in srcs]
    save(os.path.join(workdir, "project.json"), {
        "sources": [{"path": s, "dur": round(i["dur"], 3)} for s, i in zip(srcs, info)],
        "fps": info[0]["fps"], "width": info[0]["width"], "height": info[0]["height"],
        "lang": opts["--lang"], "frames_every": int(opts["--every"]), "frames": {}}, indent=1)
    prj = Project(workdir)
    print(f"відео: {len(srcs)} файл(ів), {prj.total / 60:.1f} хв, {prj.width}x{prj.height}, {prj.fps} fps")

    extract_audio16(srcs, prj.p("audio16.wav"))
    print("звук готовий")
    print("пауз:", find_gaps(prj.p("audio16.wav"), prj.p("gaps.txt")))
    procs = [] if "--no-frames" in flags else frames(srcs, prj.p("frames"), int(opts["--every"]))
    print("транскрипція (на довгому відео це найдовший крок)…", flush=True)
    whisper(workdir, "audio16.wav", "transcript", prj.lang, dtw="--dtw" in flags)
    for p in procs:
        p.wait()
    words = build_words(prj.p("transcript.json"), prj.p("audio16.wav"))
    save(prj.p("words.json"), words)
    compact(prj.p("transcript.json"), prj.p("compact.txt"))
    rms(prj.p("audio16.wav"), prj.p("rms.txt"))
    print(f"готово: {len(words)} слів. Читай {prj.p('compact.txt')}")


if __name__ == "__main__":
    main(sys.argv[1:])
