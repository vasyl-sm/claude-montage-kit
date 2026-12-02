"""python -m montage <команда> ...   (python -m montage help — список команд)"""
import os, shutil, subprocess, sys

for _s in (sys.stdout, sys.stderr):  # українська в консолі Windows
    try:
        _s.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

HELP = """Набір для монтажу відео разом із Claude Code.

Підготовка
  prep     <тека> <відео> [...]     звук, паузи, кадри, транскрипція зі словами, гучність
  doctor                            перевірити, що все встановлено

Подивитися й послухати
  around   <тека> 12:30-13:10       слова й паузи навколо таймкоду
  listen   <тека> 12:30 12:40       наново розшифрувати шматок (--words — по словах, --join — як звучить склейка)
  silence  <тека> 12:30 12:40       тиша й гучність усередині шматка
  spec     <тека> 12:30 12:33       гучність і тон по 40 мс
  sheet    <тека> 600 660 2 a.jpg   аркуш кадрів
  scenes   <відео> <тека>           розбір референсу: склейки й аркуші кадрів
  map      <тека> <edl|segs> 12:30  час у вихідному <-> час у монтажі (--back)

Монтаж стріму
  render   <тека> <edl.json> <out>  зібрати відео за списком шматків (--plan — лише порахувати)
  censor   <тека> <edl.json>        знайти лайку й дописати цензуру (--mode mute|cut|bleep|mix)
  sfx      <тека>                   синтезувати звукові ефекти
  overlays <тека> <out> <overlays.json> <hf>   субтитри, зуми, стікери, титри для HyperFrames

Монтаж уроку / запису екрана
  lesson   <тека> <lesson.json> plan|render    вирізки + прискорення пауз

Перевірка
  check    <готове_відео>           чи не лишилось позначок «виріж», відліків і лайки

Докладно: docs/tools.md. Кожна команда без аргументів показує приклад.
"""


def doctor():
    from . import common
    ok = True

    def row(name, good, info):
        nonlocal ok
        ok = ok and good
        print(("  ✓ " if good else "  ✗ ") + f"{name}: {info}")

    for t in ("ffmpeg", "ffprobe", "whisper-cli"):
        env = os.environ.get("MONTAGE_" + t.upper().replace("-", "_"))
        exe = t + (".exe" if os.name == "nt" else "")
        p = env or (os.path.join(common.ROOT, "bin", exe) if os.path.exists(os.path.join(common.ROOT, "bin", exe)) else shutil.which(t))
        row(t, bool(p), p or "не знайдено")
    try:
        v = subprocess.run([common.tool("ffmpeg"), "-version"], capture_output=True, text=True).stdout.split("\n")[0]
        num = v.split("version")[1].strip().split()[0] if "version" in v else "?"
        major = int(num.lstrip("n").split(".")[0]) if num.lstrip("n")[:1].isdigit() else 99
        row("версія ffmpeg", major >= 7, f"{num} (потрібна 7.1 або новіша)")
    except SystemExit:
        pass
    m = os.environ.get("MONTAGE_WHISPER_MODEL") or os.path.join(common.ROOT, "models", "ggml-large-v3-turbo.bin")
    row("модель whisper", os.path.exists(m), m)
    try:
        import numpy
        row("numpy", True, numpy.__version__)
    except ImportError:
        row("numpy", False, "постав: python -m pip install numpy")
    node = shutil.which("node")
    row("node (для графіки HyperFrames)", bool(node), node or "не знайдено — графіка не працюватиме, решта працює")
    try:
        row("відеокодек", True, common.encoder())
    except SystemExit:
        row("відеокодек", False, "жоден не запрацював")
    print("Усе готово." if ok else "Є проблеми — запусти встановлення з теки install/ ще раз.")
    sys.exit(0 if ok else 1)


def main():
    argv = sys.argv[1:]
    if not argv or argv[0] in ("help", "-h", "--help"):
        print(HELP)
        return
    cmd, rest = argv[0], argv[1:]
    if cmd == "doctor":
        doctor()
    from . import look
    if cmd in look.COMMANDS:
        if not rest:
            print(look.__doc__)
            return
        look.COMMANDS[cmd](rest)
        return
    mods = {"prep": "prep", "render": "engine", "censor": "censor", "sfx": "sfx", "overlays": "overlays", "lesson": "lesson"}
    if cmd not in mods:
        sys.exit(f"Невідома команда «{cmd}». Список: python -m montage help")
    import importlib
    mod = importlib.import_module("." + mods[cmd], __package__)
    if not rest:
        print(mod.__doc__)
        return
    mod.main(rest)


if __name__ == "__main__":
    main()
