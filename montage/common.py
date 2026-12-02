"""Спільне для всіх команд: пошук інструментів, таймкоди, проєкт, вибір кодека."""
import json, os, platform, shutil, subprocess, sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
UTF = {"encoding": "utf-8"}


def sec(x):
    """'12:34.5' / '1:02:03' / 754.5 -> секунди."""
    if isinstance(x, (int, float)):
        return float(x)
    return sum(float(p) * 60 ** i for i, p in enumerate(reversed(str(x).strip().split(":"))))


def ts(t, dec=2):
    """Секунди -> 'хв:сс.сс'."""
    m = int(t // 60)
    return f"{m}:{t - m * 60:0{3 + dec}.{dec}f}"


def die(msg):
    sys.exit("ПОМИЛКА: " + msg)


def tool(name):
    """Шлях до ffmpeg / ffprobe / whisper-cli: змінна MONTAGE_<NAME>, тека bin/ набору або PATH."""
    env = os.environ.get("MONTAGE_" + name.upper().replace("-", "_"))
    if env:
        return env
    exe = name + (".exe" if os.name == "nt" else "")
    local = os.path.join(ROOT, "bin", exe)
    if os.path.exists(local):
        return local
    found = shutil.which(name)
    if not found:
        die(f"не знайдено «{name}». Запусти встановлення з теки install/ (див. README).")
    return found


def model():
    p = os.environ.get("MONTAGE_WHISPER_MODEL") or os.path.join(ROOT, "models", "ggml-large-v3-turbo.bin")
    if not os.path.exists(p):
        die(f"немає моделі whisper: {p}. Запусти встановлення з теки install/.")
    return p


def run(cmd, **kw):
    return subprocess.run(cmd, check=True, **kw)


def out(cmd, stderr=False, **kw):
    """Запускає команду й повертає її текст (stdout або stderr)."""
    r = subprocess.run(cmd, capture_output=True, encoding="utf-8", errors="replace", **kw)
    return r.stderr if stderr else r.stdout


def load(path):
    with open(path, **UTF) as f:
        return json.load(f)


def save(path, data, **kw):
    with open(path, "w", **UTF) as f:
        json.dump(data, f, ensure_ascii=False, **kw)


def probe(path):
    """Тривалість, fps, розмір відео."""
    d = json.loads(out([tool("ffprobe"), "-v", "error", "-select_streams", "v:0", "-show_entries",
                        "stream=width,height,r_frame_rate:format=duration", "-of", "json", path]))
    if not d.get("streams"):
        die(f"не вдалося прочитати відео: {path}")
    st = d["streams"][0]
    n, m = st["r_frame_rate"].split("/")
    return {"dur": float(d["format"]["duration"]), "fps": round(float(n) / float(m), 3),
            "width": st["width"], "height": st["height"]}


def duration(path):
    return float(out([tool("ffprobe"), "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", path]))


class Project:
    """Робоча тека одного відео: project.json + усе, що наготувала команда prep."""

    def __init__(self, workdir):
        self.dir = os.path.abspath(os.path.expanduser(workdir))
        cfg = self.p("project.json")
        if not os.path.exists(cfg):
            die(f"у теці {self.dir} немає project.json. Спершу: python -m montage prep <тека> <відео>")
        self.cfg = load(cfg)
        self.sources = self.cfg["sources"]
        self.fps = self.cfg["fps"]
        self.width, self.height = self.cfg["width"], self.cfg["height"]
        self.lang = self.cfg.get("lang", "uk")
        self.offsets, t = [], 0.0
        for s in self.sources:
            self.offsets.append(t)
            t += s["dur"]
        self.total = t

    def p(self, *a):
        return os.path.join(self.dir, *a)

    def t(self, x):
        """Таймкод на спільній шкалі. 'A3:50' / 'B12:00' — час у файлі A чи B; без літери — файл A."""
        if isinstance(x, (int, float)):
            return float(x)
        x = str(x).strip()
        if x[:1].isalpha():
            i = ord(x[0].upper()) - ord("A")
            if i >= len(self.sources):
                die(f"таймкод {x}: у проєкті лише {len(self.sources)} файл(ів)")
            return self.offsets[i] + sec(x[1:])
        return sec(x)

    def locate(self, t):
        """Час на спільній шкалі -> (номер файлу, шлях, час у файлі)."""
        for i in reversed(range(len(self.sources))):
            if t >= self.offsets[i] - 1e-6:
                return i, self.sources[i]["path"], t - self.offsets[i]
        return 0, self.sources[0]["path"], t

    def label(self, t, dec=2):
        """Час на спільній шкалі -> 'B 12:00.00' (або просто час, якщо файл один)."""
        i, _, lt = self.locate(t)
        return (chr(65 + i) + " " if len(self.sources) > 1 else "") + ts(lt, dec)

    def words(self):
        return load(self.p("words.json"))

    def gaps(self):
        with open(self.p("gaps.txt"), **UTF) as f:
            return [tuple(map(float, l.split())) for l in f if l.strip()]


# ---------- кодек ----------
_enc = None


def encoder():
    """Найшвидший робочий відеокодек на цій машині (або MONTAGE_ENCODER)."""
    global _enc
    if _enc:
        return _enc
    forced = os.environ.get("MONTAGE_ENCODER")
    if forced:
        cands = [forced]
    elif platform.system() == "Darwin":
        cands = ["hevc_videotoolbox", "libx264"]
    else:
        cands = ["h264_nvenc", "h264_qsv", "h264_amf", "libx264"]
    for c in cands:
        r = subprocess.run([tool("ffmpeg"), "-v", "error", "-f", "lavfi", "-i", "color=c=black:s=640x360:r=30:d=0.2",
                            "-c:v", c, "-f", "null", "-"], capture_output=True)
        if r.returncode == 0:
            _enc = c
            return c
    die("жоден відеокодек не запрацював: " + ", ".join(cands))


def vcodec_args(bitrate=None):
    """Аргументи ffmpeg для кодування відео. bitrate ('9M') — для запису екрана з великою роздільністю."""
    c = encoder()
    if c == "hevc_videotoolbox":
        a = ["-c:v", c] + (["-b:v", bitrate] if bitrate else ["-q:v", "62"]) + ["-tag:v", "hvc1"]
    elif c == "h264_videotoolbox":
        a = ["-c:v", c, "-b:v", bitrate or "16M"]
    elif c == "h264_nvenc":
        a = ["-c:v", c, "-preset", "p5", "-rc", "vbr", "-cq", "21", "-b:v", "0"]
    elif c == "h264_qsv":
        a = ["-c:v", c, "-global_quality", "21"]
    elif c == "h264_amf":
        a = ["-c:v", c, "-rc", "cqp", "-qp_i", "20", "-qp_p", "22"]
    elif c == "libx264":
        a = ["-c:v", c, "-crf", "18", "-preset", "veryfast"]
    else:
        a = ["-c:v", c] + (["-b:v", bitrate] if bitrate else [])
    return a + ["-pix_fmt", "yuv420p"]


def hwaccel():
    return ["-hwaccel", "videotoolbox"] if platform.system() == "Darwin" else []


def jobs():
    """Скільки частин рендерити паралельно."""
    env = os.environ.get("MONTAGE_JOBS")
    if env:
        return int(env)
    return 4 if platform.system() == "Darwin" else 2
