"""Інструменти «подивитися й послухати»: ними агент знаходить моменти й перевіряє межі склейок.

  around  <тека> 12:30-13:10 [...]         слова з таймкодами й паузи в цьому проміжку
  listen  <тека> 12:30 12:40 [...] [--words] [--join]   наново розшифрувати короткий шматок (точні межі)
  silence <тека> 12:30 12:40 [дБ]          тиша й гучність по 0,1 с усередині шматка
  spec    <тека> 12:30 12:33               гучність і тон по 40 мс (шукати писк, клацання, вдих)
  sheet   <тека> 600 660 2 sheet.jpg [стовпців]   аркуш кадрів: з 600 с до 660 с, кожні 2 с
  scenes  <відео> <тека_результату> [поріг]     склейки в чужому відео-референсі + аркуші кадрів
  map     <тека> <edl.json|segs.json> 12:30 [...] [--back]   час стріму -> час у монтажі (--back навпаки)
  check   <готове_відео> [--lang uk] [--words слово,слово]    розшифрувати результат і знайти позначки й лайку
"""
import math, os, re, shutil, subprocess, sys, tempfile
import numpy as np
from .common import UTF, Project, die, duration, load, out, run, sec, tool, ts, model
from . import censor
from .prep import hallucination

MARKERS = r"виріж|обріж|обрізк|скіп|дубль|перезапи|пауз|стоп|три,? два,? один|3,? 2,? 1"


def _whisper_txt(wav, lang, extra=()):
    """Розшифровує короткий wav і повертає json whisper."""
    d = os.path.dirname(wav)
    base = os.path.splitext(os.path.basename(wav))[0]
    subprocess.run([tool("whisper-cli"), "-m", model(), "-l", lang, "-t", str(min(8, os.cpu_count() or 4)),
                    "-mc", "0", "-oj", "-of", base, "-f", os.path.basename(wav), *extra],
                   cwd=d, capture_output=True)
    return load(os.path.join(d, base + ".json"))["transcription"]


def around(argv):
    prj = Project(argv[0])
    words, gaps = prj.words(), prj.gaps()
    for arg in argv[1:]:
        a, b = [prj.t(x) for x in arg.split("-")]
        ev = [(s, f"{prj.label(s)} {w}") for s, e, w in words if a - 0.01 <= s <= b]
        ev += [(g[0], f"   ~~пауза {prj.label(g[0])}–{prj.label(g[1])} ({g[2]:.2f} с)") for g in gaps if g[1] >= a and g[0] <= b]
        print(f"=== {arg}")
        line = []
        for s, txt in sorted(ev):
            if txt.startswith("   ~~"):
                if line: print(" ".join(line)); line = []
                print(txt)
            else:
                line.append(txt)
        if line: print(" ".join(line))


def _cut_wav(prj, pairs, dst):
    """Вирізає звук шматків (на спільній шкалі) в один wav 16 кГц."""
    ins = []
    for a, b in pairs:
        _, src, la = prj.locate(a)
        ins += ["-ss", f"{la:.3f}", "-to", f"{la + b - a:.3f}", "-i", src]
    fc = "".join(f"[{i}:a]" for i in range(len(pairs))) + f"concat=n={len(pairs)}:v=0:a=1[o]"
    run([tool("ffmpeg"), "-v", "error", "-y", *ins, "-filter_complex", fc, "-map", "[o]", "-ar", "16000", "-ac", "1", dst])


def listen(argv):
    """Таймкоди загальної транскрипції на тихих ділянках «пливуть» до 20 с — межі звіряємо так."""
    flags = {a for a in argv if a.startswith("--")}
    pos = [a for a in argv if not a.startswith("--")]
    prj = Project(pos[0])
    t = [prj.t(x) for x in pos[1:]]
    pairs = list(zip(t[::2], t[1::2]))
    tmp = tempfile.mkdtemp(prefix="montage_")
    wav = os.path.join(tmp, "t.wav")
    try:
        if "--join" in flags:  # як звучатиме склейка
            _cut_wav(prj, pairs, wav)
            txt = " ".join(x["text"].strip() for x in _whisper_txt(wav, prj.lang))
            print(" + ".join(f"{prj.label(a)}–{prj.label(b)}" for a, b in pairs), ":", txt)
            return
        for a, b in pairs:
            _cut_wav(prj, [(a, b)], wav)
            if "--words" in flags:
                tr = _whisper_txt(wav, prj.lang, ("-ml", "1", "-sow"))
                print(f"=== {prj.label(a)}")
                print(" ".join(f"{prj.label(a + x['offsets']['from'] / 1000, 1)} {x['text'].strip()}"
                               for x in tr if x["text"].strip()))
            else:
                print(f"{prj.label(a)}–{prj.label(b)}:", " ".join(x["text"].strip() for x in _whisper_txt(wav, prj.lang)))
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def silence(argv):
    prj = Project(argv[0])
    a, b = prj.t(argv[1]), prj.t(argv[2])
    db = argv[3] if len(argv) > 3 else "-35"
    _, src, la = prj.locate(a)
    base = [tool("ffmpeg"), "-hide_banner", "-ss", f"{la:.3f}", "-to", f"{la + b - a:.3f}", "-i", src, "-vn"]
    r = out(base + ["-af", f"silencedetect=n={db}dB:d=0.1", "-f", "null", "-"], stderr=True)
    print("тиша:", " ".join(f"{'<' if k == 'start' else '>'}{prj.label(float(v) + a)}"
                            for k, v in re.findall(r"silence_(start|end): ([\d.]+)", r)))
    r = out(base + ["-af", "asetnsamples=4800,astats=metadata=1:reset=1,ametadata=print:key=lavfi.astats.Overall.RMS_level",
                    "-f", "null", "-"], stderr=True)
    tt = re.findall(r"pts_time:([\d.]+)", r); lv = re.findall(r"RMS_level=([-\d.inf]+)", r)
    print("гучність:", " ".join(f"{prj.label(float(t) + a, 1)}:{float(l):.0f}" for t, l in zip(tt, lv) if "inf" not in l))


def spec(argv):
    prj = Project(argv[0])
    t0, t1 = prj.t(argv[1]), prj.t(argv[2])
    tmp = tempfile.mkdtemp(prefix="montage_")
    try:
        wav = os.path.join(tmp, "s.wav")
        _cut_wav(prj, [(t0, t1)], wav)
        import wave
        w = wave.open(wav); sr = w.getframerate()
        a = np.frombuffer(w.readframes(w.getnframes()), dtype=np.int16).astype(np.float32) / 32768
        w.close()
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    hop = 0.04
    for t in np.arange(0, t1 - t0, hop):
        s = a[int(t * sr):int((t + hop) * sr)]
        if len(s) < 10:
            break
        r = 20 * np.log10(np.sqrt(np.mean(s * s)) + 1e-9)
        f = np.abs(np.fft.rfft(s * np.hanning(len(s)))); fr = np.fft.rfftfreq(len(s), 1 / sr)
        print(f"{prj.label(t0 + t)} {r:6.1f} дБ  пік {fr[np.argmax(f)]:6.0f} Гц  тональність {f.max() / (f.mean() + 1e-9):6.1f} "
              + "#" * max(0, int((r + 60) / 2)))


def _sheet(src, t0, t1, step, dst, cols=8, width=320):
    tmp = tempfile.mkdtemp(prefix="montage_")
    try:
        times = list(np.arange(t0, t1, step))
        procs = []
        for i, t in enumerate(times):
            procs.append(subprocess.Popen([tool("ffmpeg"), "-v", "error", "-y", "-ss", f"{t:.3f}", "-i", src, "-frames:v", "1",
                                           "-vf", f"scale={width}:-2", "-q:v", "5", os.path.join(tmp, f"{i:04d}.jpg")]))
            if len(procs) == 8:
                [p.wait() for p in procs]; procs = []
        [p.wait() for p in procs]
        rows = math.ceil(len(times) / cols)
        run([tool("ffmpeg"), "-v", "error", "-y", "-i", os.path.join(tmp, "%04d.jpg"), "-vf", f"tile={cols}x{rows}",
             "-frames:v", "1", "-update", "1", dst])
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    return len(times)


def sheet(argv):
    prj = Project(argv[0])
    t0, t1, step = prj.t(argv[1]), prj.t(argv[2]), float(argv[3])
    _, src, la = prj.locate(t0)
    n = _sheet(src, la, la + t1 - t0, step, argv[4], int(argv[5]) if len(argv) > 5 else 8)
    print(f"{n} кадрів → {argv[4]} (зліва направо, згори вниз; крок {step} с)")


def scenes(argv):
    """Розбір референсу: де стоять склейки (темп монтажу) і як виглядає відео загалом."""
    src, outdir = argv[0], argv[1]
    thr = argv[2] if len(argv) > 2 else "0.3"
    os.makedirs(outdir, exist_ok=True)
    r = out([tool("ffmpeg"), "-hide_banner", "-i", src, "-an", "-vf", f"select='gt(scene,{thr})',showinfo", "-f", "null", "-"],
            stderr=True)
    cuts = [float(x) for x in re.findall(r"pts_time:([\d.]+)", r)]
    with open(os.path.join(outdir, "cuts.txt"), "w", **UTF) as f:
        f.write("\n".join(f"{c:.3f}" for c in cuts))
    dur = duration(src)
    gaps = np.diff([0] + cuts + [dur]) if cuts else np.array([dur])
    print(f"тривалість {dur / 60:.1f} хв, склейок {len(cuts)}, медіанний план {np.median(gaps):.1f} с, "
          f"склейок на хвилину {len(cuts) / (dur / 60):.1f}")
    n = 6
    for i in range(n):
        a, b = dur * i / n, dur * (i + 1) / n
        _sheet(src, a, b, (b - a) / 40, os.path.join(outdir, f"t_{i + 1}.jpg"))
    print(f"аркуші кадрів: {outdir}/t_1.jpg … t_{n}.jpg, склейки: {outdir}/cuts.txt")


def tmap(argv):
    back = "--back" in argv
    pos = [a for a in argv if not a.startswith("--")]
    prj = Project(pos[0])
    e = load(pos[1])
    if e and isinstance(e[0], dict):  # edl уроку
        rows = [(x["src_a"], x["src_b"], x["out_a"], x["speed"]) for x in e]
    else:  # segs стріму
        rows = [(s, en, o, 1.0) for s, en, f, i, o in e]
    for a in pos[2:]:
        if back:
            t = sec(a)
            hit = [f"{prj.label(sa + (t - o) * sp)} (×{sp:g})" for sa, sb, o, sp in rows if o <= t <= o + (sb - sa) / sp]
            print(a, "→ у вихідному:", hit[0] if hit else "поза монтажем")
        else:
            t = prj.t(a)
            hit = [ts(o + (t - sa) / sp) for sa, sb, o, sp in rows if sa <= t <= sb]
            if hit:
                print(a, "→ у монтажі:", ", ".join(hit))
            else:
                nxt = sorted((sa, o) for sa, sb, o, sp in rows if sa > t)
                print(a, "→ вирізано; найближче далі:", ts(nxt[0][1]) if nxt else "кінець")


def check(argv):
    """Після рендеру: чи не лишилось у відео «оце виріж», відліків і лайки."""
    lang, extra = "uk", ""
    if "--lang" in argv: lang = argv[argv.index("--lang") + 1]
    if "--words" in argv: extra = argv[argv.index("--words") + 1]
    video = argv[0]
    tmp = tempfile.mkdtemp(prefix="montage_")
    try:
        wav = os.path.join(tmp, "c.wav")
        run([tool("ffmpeg"), "-v", "error", "-y", "-i", video, "-vn", "-ac", "1", "-ar", "16000", wav])
        tr = _whisper_txt(wav, lang, ("-sns",))
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    pat = MARKERS + ("|" + "|".join(re.escape(w.strip()) for w in extra.split(",") if w.strip()) if extra else "")
    rx_mark, rx_bad, hits = re.compile(pat, re.I), censor.pattern(), 0
    for seg in tr:
        txt = seg["text"].strip()
        if hallucination(txt):
            continue
        bad = [w for w in re.findall(r"[\w*ʼ']+", txt.lower()) if rx_bad.match(w)]
        if rx_mark.search(txt) or bad:
            hits += 1
            print(f"{ts(seg['offsets']['from'] / 1000)}  {txt}")
    print(f"підозрілих місць: {hits}. Кожне переслухай: «стоп» чи «пауза» можуть бути звичайною мовою.")


COMMANDS = {"around": around, "listen": listen, "silence": silence, "spec": spec, "sheet": sheet,
            "scenes": scenes, "map": tmap, "check": check}
