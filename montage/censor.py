"""censor — знаходить лайку в шматках EDL і дописує в нього список цензури.

python -m montage censor <робоча_тека> <edl.json> [--mode mute|cut|bleep|mix] [--list]

  mute  — глушить середину слова, перший звук лишається («х…ня»). Стандарт.
  cut   — «запинка»: лишає перший склад, решту слова вирізає разом із відео.
  bleep — класичний писк 1 кГц.
  mix   — чергує mute і cut, щоб не звучало одноманітно.
  --list — лише показати знайдені слова, EDL не чіпати.

Власні слова (по одному кореню на рядок) можна дописати у файл badwords.txt у робочій теці.
"""
import os, re, sys
from .common import UTF, Project, die, load, save, sec, ts

STEMS = ("бля|бл\\*|сук(?!н)|сучар|хуй|хуя|хує|хуї|хуйн|нахуй|нахуя|похуй|пизд|пізд|пізж|єба|єбу|ёб|їба|їбу|їбн|йоб|"
         "еба|ебу|ебан|уєб|уйоб|ахує|ахуї|охує|охуї|залуп|долбо|довбо|ніхуя|нихуя|ніхуй|трахн")


def pattern(prj=None):
    stems = STEMS
    extra = prj.p("badwords.txt") if prj else None
    if extra and os.path.exists(extra):
        with open(extra, **UTF) as f:
            more = [re.escape(l.strip().lower()) for l in f if l.strip() and not l.startswith("#")]
        if more:
            stems += "|" + "|".join(more)
    return re.compile(f"^({stems})", re.I)


def bad_words(words, a, b, rx):
    """Слова з лайкою, що починаються в [a, b): [(початок, кінець, текст), ...]."""
    res = []
    for s, e, t in words:
        if a <= s < b and rx.match(re.sub(r"[^\wʼ'*]", "", t.lower())):
            res.append((s, e, t))
    return res


def mute_mid(s, e):
    """Лишаємо перший звук, глушимо решту слова."""
    a = s + min(0.07, (e - s) * 0.3)
    b = e - 0.02
    if b - a < 0.1:
        b = a + 0.1
    return [round(a, 3), round(b, 3), "mute"]


def stutter_cut(s, e):
    """Лишаємо перший склад, решту вирізаємо."""
    return [round(s + min(0.09, (e - s) * 0.35), 3), round(e, 3), "cut"]


def bleep(s, e):
    return [round(s + 0.02, 3), round(e - 0.01, 3), "bleep"]


def main(argv):
    mode = "mute"
    if "--mode" in argv:
        mode = argv[argv.index("--mode") + 1]
    pos = [a for i, a in enumerate(argv) if not a.startswith("--") and (i == 0 or argv[i - 1] != "--mode")]
    if len(pos) < 2:
        die("приклад: python -m montage censor work/stream1 work/stream1/edl.json --mode mix")
    prj = Project(pos[0])
    edl = load(pos[1])
    words, rx = prj.words(), pattern(prj)
    cen, seen, k = [], set(), 0
    for it in edl["items"]:
        for s, e, t in bad_words(words, sec(it["a"]), sec(it["b"]), rx):
            if (s, e) in seen:
                continue
            seen.add((s, e))
            if "--list" in argv:
                print(ts(s), t)
                continue
            m = ["mute", "cut", "mute"][k % 3] if mode == "mix" else mode
            k += 1
            cen.append({"mute": mute_mid, "cut": stutter_cut, "bleep": bleep}[m](s, e))
    if "--list" in argv:
        print(len(seen), "слів")
        return
    edl["censor"] = sorted(cen)
    save(pos[1], edl, indent=1)
    print(f"зацензуровано {len(cen)} слів ({mode}) → {pos[1]}")


if __name__ == "__main__":
    main(sys.argv[1:])
