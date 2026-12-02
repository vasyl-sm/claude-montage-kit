"""overlays — збирає проєкт HyperFrames поверх змонтованого відео:
субтитри по словах, зуми, тряска, стікери, штамп, розділи, титр, плашка з іменем, смужка прогресу, кінцівка, звукові ефекти.

python -m montage overlays <робоча_тека> <тека_рендеру> <overlays.json> <тека_hyperframes>

<тека_рендеру> — результат команди render (segs.json, edl.json, final.mp4).
<тека_hyperframes> — проєкт, створений `npx hyperframes init`; команда перезаписує в ньому index.html,
кладе відео в assets/base.mp4 і ефекти в assets/sfx/. Далі: `npx hyperframes check` і `npx hyperframes render`.

overlays.json (усі поля необов'язкові; час подій — час ВИХІДНОГО стріму):
  {"title":       {"lines": ["ШУКАЛИ ПОЛІЦІЮ", "ЗНАЙШЛИ ЦЕРКВУ"], "sub": "PROJECT ZOMBOID · НАЗВА КАНАЛУ"},
   "lower_third": {"name": "Нік", "sub": "VTUBER · TWITCH"},
   "end_card":    {"line": "ДЯКУЮ, ЩО ДИВИЛИСЬ!", "button": "ПІДПИШИСЬ", "sub": ""},
   "captions":    {"enabled": true, "max_words": 4, "max_chars": 24},
   "progress":    true,
   "chapter_label": "РОЗДІЛ",
   "badges":      {"chat": "ЧАТ"},          // плашка, поки на екрані кадрування з такою назвою
   "keep_zone":   [0, 540],                 // смуга x, де сидить веб-камера/моделька: зум не ріже її навпіл
   "events": [
     {"type": "zoom",    "at": "87:39.8", "hold": 3.6, "scale": 1.45, "focus": [960, 520]},
     {"type": "zoom",    "at": "90:53.8", "hold": 1.7, "scale": 1.75, "focus": [250, 770], "snap": true},
     {"type": "shake",   "at": "90:54.0", "amp": 14},
     {"type": "sticker", "at": "90:54.0", "text": "ТЕКСТ!", "dur": 1.6, "color": "red", "rot": 5},
     {"type": "stamp",   "at": "99:57.4", "text": "ЦЕ ЦЕРКВА", "dur": 8.2},
     {"type": "sfx",     "at": "103:22.2", "name": "ding", "vol": 0.35},
     {"type": "shake_on_censor", "from": "109:51", "to": "110:20"}
   ]}
Кольори стікерів: yel, red, wht, blu. Ефекти: whoosh, pop, hit, scratch, ding, riser.
"""
import html, os, re, shutil, sys
from .common import UTF, Project, die, duration, load, sec
from . import sfx as sfxmod


def build(prj, outdir, ov, hf):
    W, H = prj.width, prj.height
    segs = load(os.path.join(outdir, "segs.json"))
    edl = load(os.path.join(outdir, "edl.json"))
    words, items = prj.words(), edl["items"]
    assets = os.path.join(hf, "assets")
    os.makedirs(assets, exist_ok=True)
    base = os.path.join(assets, "base.mp4")
    final = os.path.join(outdir, "final.mp4")
    if not os.path.exists(final):
        die(f"немає {final}: спершу зроби render")
    if not os.path.exists(base) or os.path.getmtime(base) < os.path.getmtime(final):
        shutil.copyfile(final, base)
    sfxmod.make(os.path.join(assets, "sfx"))
    base_dur = duration(base)
    title, lt_cfg, end = ov.get("title"), ov.get("lower_third"), ov.get("end_card")
    END_EXTRA = 3.5 if end else 0.0
    TOTAL = round(base_dur + END_EXTRA, 3)

    def is_cold(i):
        return items[i].get("tag") == "cold"

    def so(t, allow_cold=False, strict=False):
        """Час стріму -> час у монтажі (перше входження поза холодним стартом)."""
        t = sec(t)
        for s, e, f, i, o in segs:
            if s <= t < e and (allow_cold or not is_cold(i)):
                return round(o + t - s, 3)
        if strict:  # подія на вирізаному місці: до 0,5 с уперед ще прив'язуємо, далі — пропускаємо
            near = [o for s, e, f, i, o in segs if 0 <= s - t <= 0.5 and not is_cold(i)]
            return round(near[0], 3) if near else None
        best = None
        for s, e, f, i, o in segs:  # вирізано — беремо найближчий наступний шматок
            if s >= t and not is_cold(i) and (best is None or s < best[0]):
                best = (s, o)
        return round(best[1], 3) if best else None

    cold_end = round(sum(e - s for s, e, f, i, o in segs if is_cold(i)), 3)

    # ---------------- субтитри ----------------
    cens = edl.get("censor", [])

    def censored(s, e):
        for c0, c1, m in cens:
            if c0 < e and c1 > s:
                return m
        return None

    def mask(w):
        letters = re.sub(r"[^\w]", "", w)
        if not letters: return w
        if len(letters) <= 2: return letters[0] + "*"
        if len(letters) <= 4: return letters[0] + "*" * (len(letters) - 1)
        return letters[0] + "**" + letters[-2:]

    cap = {"enabled": True, "max_words": 4, "max_chars": 24, **(ov.get("captions") or {})}
    ow = []
    if cap["enabled"]:
        for s, e, f, i, o in segs:
            for ws, we, t in words:
                if s <= ws < e:
                    t0 = o + ws - s; t1 = o + min(we, e) - s
                    txt = t.strip().upper()
                    txt = re.sub(r"^[^\w*]+", "", txt)
                    txt = re.sub(r"[^\w?!*ʼ'’-]+$", "", txt)
                    if not txt: continue
                    c = censored(ws, we)
                    if c: txt = mask(txt)
                    ow.append([round(t0, 3), round(max(t1, t0 + 0.12), 3), txt, c])
        ow.sort()
    title_win = (cold_end - 0.05, cold_end + 3.7) if title else (-1, -1)
    end_start = base_dur - 2.0 if end else TOTAL + 1
    groups, cur = [], []
    for w in ow:
        if title_win[0] <= w[0] < title_win[1] or w[0] >= end_start:
            continue
        if cur:
            gap = w[0] - cur[-1][1]
            chars = sum(len(x[2]) + 1 for x in cur)
            if (gap > 0.35 or len(cur) >= cap["max_words"] or chars + len(w[2]) > cap["max_chars"]
                    or re.search(r"[?!]$", cur[-1][2])):
                groups.append(cur); cur = []
        cur.append(w)
    if cur: groups.append(cur)
    cap_html, cap_js = [], []
    for gi, g in enumerate(groups):
        g0 = max(0.0, g[0][0] - 0.04)
        nxt = groups[gi + 1][0][0] - 0.04 if gi + 1 < len(groups) else TOTAL
        g1 = min(g[-1][1] + 0.3, nxt)
        spans = "".join(f'<span class="w{" c" if w[3] else ""}" id="g{gi}w{j}">{html.escape(w[2])}</span> '
                        for j, w in enumerate(g))
        cap_html.append(f'<div class="grp" id="g{gi}">{spans.strip()}</div>')
        cap_js.append(f'cg({gi},{g0:.3f},{g1:.3f},[{",".join(f"{w[0]:.3f}" for w in g)}]);')

    # ---------------- події ----------------
    ev_js, ov_html, sfx = [], [], []

    def add_sfx(name, t, vol=0.55):
        if t is None or t < 0 or name not in sfxmod.DUR: return
        sfx.append((name, round(t, 3), sfxmod.DUR[name], vol))

    keep = ov.get("keep_zone")

    def clamp_xy(sc, fx, fy):
        x = W / 2 - sc * fx; y = H / 2 - sc * fy
        x = min(0, max(W * (1 - sc), x)); y = min(0, max(H * (1 - sc), y))
        if keep:  # веб-камера або вся в кадрі, або її немає зовсім
            k0, k1 = keep
            left = -x / sc
            if k0 + 20 < left < k1:
                x = -k1 * sc if left > (k0 + k1) / 2.7 else -k0 * sc
        return round(x, 1), round(y, 1)

    def zoom(t, hold, sc, fx, fy, snap=False):
        if t is None: return
        x, y = clamp_xy(sc, fx, fy)
        if snap:  # різкий наїзд на реакцію
            ev_js.append(f'tl.to("#cam",{{scale:{sc},x:{x},y:{y},duration:0.22,ease:"expo.out"}},{t:.3f});')
        else:     # плавний наїзд зі свистом
            ev_js.append(f'tl.to("#cam",{{scale:{sc},x:{x},y:{y},duration:0.7,ease:"power2.inOut"}},{t:.3f});')
            add_sfx("whoosh", t - 0.05, 0.35)
        ev_js.append(f'tl.to("#cam",{{scale:1,x:0,y:0,duration:0.45,ease:"power2.inOut"}},{t + hold:.3f});')

    def shake(t, n=8, amp=14, sound=True):
        if t is None: return
        pat = [(1, -0.6), (-0.8, 0.9), (0.7, 0.5), (-0.5, -0.8), (0.4, 0.6), (-0.3, -0.3), (0.2, 0.2), (0, 0)]
        for k in range(n):
            dx, dy = pat[k % len(pat)]
            if k == n - 1: dx = dy = 0
            ev_js.append(f'tl.to("#shk",{{x:{dx * amp:.1f},y:{dy * amp:.1f},duration:0.04,ease:"none"}},{t + k * 0.04:.3f});')
        if sound: add_sfx("hit", t, 0.45)

    stk = [0]

    def sticker(t, text, dur=2.0, cls="yel", x=None, y=170, rot=-4):
        if t is None: return
        sid = f"st{stk[0]}"; stk[0] += 1
        pos = f"left:0;right:0;top:{y}px;" if x is None else f"left:{x}px;top:{y}px;"
        ov_html.append(f'<div class="clip stkwrap" id="{sid}" data-start="{t:.3f}" data-duration="{dur:.3f}" '
                       f'data-track-index="5" style="{pos}"><div class="stk {cls}" style="--r:{rot}deg">{html.escape(text)}</div></div>')
        ev_js.append(f'tl.fromTo("#{sid} .stk",{{scale:0.4,opacity:0}},{{scale:1,opacity:1,duration:0.28,ease:"back.out(2)"}},{t:.3f});')
        ev_js.append(f'tl.to("#{sid} .stk",{{scale:0.85,opacity:0,duration:0.15,ease:"power2.in"}},{t + dur - 0.17:.3f});')
        add_sfx("pop", t, 0.5)

    def stamp(t, text, dur=8.2):
        if t is None: return
        sid = f"stamp{stk[0]}"; stk[0] += 1
        ov_html.append(f'<div class="clip stamp" id="{sid}" data-start="{t:.3f}" data-duration="{dur:.3f}" data-track-index="6">'
                       f'<div class="stampin">{html.escape(text)}</div></div>')
        ev_js.append(f'tl.fromTo("#{sid} .stampin",{{scale:2.6,opacity:0}},{{scale:1,opacity:1,duration:0.22,ease:"power4.in"}},{t:.3f});')
        ev_js.append(f'tl.to("#{sid} .stampin",{{opacity:0,duration:0.2}},{t + dur - 0.25:.3f});')
        add_sfx("scratch", t - 0.3, 0.6); add_sfx("hit", t + 0.22, 0.6)

    for ev in ov.get("events", []):
        k = ev["type"]
        if k == "shake_on_censor":
            a, b = sec(ev["from"]), sec(ev["to"])
            for s, e, m in cens:
                if a <= s < b:
                    for o in sorted({x for x in (so(s, True), so(s)) if x is not None}):
                        ev_js.append(f'tl.to("#shk",{{x:10,y:-8,duration:0.04}},{o:.3f});'
                                     f'tl.to("#shk",{{x:-8,y:6,duration:0.04}},{o + 0.04:.3f});'
                                     f'tl.to("#shk",{{x:0,y:0,duration:0.05}},{o + 0.08:.3f});')
            continue
        t = so(ev["at"], strict=True)
        if t is None:
            print(f"увага: подія {k} на {ev['at']} не потрапила в монтаж — пропускаю")
            continue
        if k == "zoom":
            fx, fy = ev.get("focus", [W / 2, H / 2])
            zoom(t, ev.get("hold", 3.0), ev.get("scale", 1.5), fx, fy, ev.get("snap", False))
        elif k == "shake":
            shake(t, amp=ev.get("amp", 14))
        elif k == "sticker":
            sticker(t, ev["text"], ev.get("dur", 2.0), ev.get("color", "yel"), ev.get("x"), ev.get("y", 170), ev.get("rot", -4))
        elif k == "stamp":
            stamp(t, ev["text"], ev.get("dur", 8.2))
        elif k == "sfx":
            add_sfx(ev["name"], t, ev.get("vol", 0.5))
        else:
            die(f"невідомий тип події: {k}")

    # ---------------- розділи ----------------
    chap_html, ticks = [], []
    label = ov.get("chapter_label", "РОЗДІЛ")
    for n, ch in enumerate(edl.get("chapters", []), 1):
        t = so(ch["src"])
        if t is None: continue
        if n == 1 and title: t = max(t, cold_end + 3.9)
        cid = f"ch{n}"
        chap_html.append(f'<div class="clip chap" id="{cid}" data-start="{t:.3f}" data-duration="3.0" data-track-index="4">'
                         f'<div class="chin"><div class="chn">{html.escape(label)} {n}</div><div class="cht">{html.escape(ch["title"])}</div></div></div>')
        ev_js.append(f'tl.fromTo("#{cid} .chin",{{clipPath:"inset(0 100% 0 0)",x:-30}},{{clipPath:"inset(0 0% 0 0)",x:0,duration:0.5,ease:"expo.out"}},{t:.3f});')
        ev_js.append(f'tl.to("#{cid} .chin",{{opacity:0,x:-20,duration:0.25,ease:"power2.in"}},{t + 2.72:.3f});')
        add_sfx("whoosh", t - 0.08, 0.4)
        ticks.append(t / base_dur * 100)

    # ---------------- плашки кадрувань ----------------
    for s, e, f, i, o in segs:
        text = (ov.get("badges") or {}).get(f)
        if text:
            cid = f"bdg{int(o * 10)}"
            ov_html.append(f'<div class="clip chatb" id="{cid}" data-start="{o:.3f}" data-duration="{e - s:.3f}" data-track-index="7"><span>{html.escape(text)}</span></div>')
            ev_js.append(f'tl.fromTo("#{cid} span",{{y:-30,opacity:0}},{{y:0,opacity:1,duration:0.3,ease:"back.out(2)"}},{o:.3f});')
            add_sfx("pop", o, 0.4)

    # ---------------- титр, плашка з іменем, прогрес, кінцівка ----------------
    blocks, js = [], []
    if title:
        add_sfx("riser", cold_end - 1.15, 0.5); add_sfx("hit", cold_end, 0.65)
        lines = title.get("lines", [])
        rows = "".join(f'<div class="tl{min(k + 1, 2)}">' + " ".join(f'<span class="tw">{html.escape(w)}</span>' for w in ln.split())
                       + "</div>" for k, ln in enumerate(lines))
        blocks.append(f'<div id="title" class="clip" data-start="{cold_end:.3f}" data-duration="3.7" data-track-index="8" data-track-kind="graphics">'
                      f'<div id="tscrim"></div><div id="tbox">{rows}<div class="tsub">{html.escape(title.get("sub", ""))}</div></div></div>')
        js.append(f"""tl.fromTo("#tscrim", {{ opacity: 0 }}, {{ opacity: 1, duration: 0.18, ease: "power2.out" }}, {cold_end:.3f});
gsap.utils.toArray("#tbox .tw").forEach((el, k) => {{
  tl.fromTo(el, {{ opacity: 0, filter: "blur(10px)", scale: 1.12 }}, {{ opacity: 1, filter: "blur(0px)", scale: 1, duration: 0.2, ease: "power3.out" }}, {cold_end:.3f} + 0.08 + k * 0.09);
}});
tl.fromTo(".tsub", {{ opacity: 0, y: 16 }}, {{ opacity: 1, y: 0, duration: 0.5, ease: "expo.out" }}, {cold_end + 0.5:.3f});
tl.to("#tbox", {{ opacity: 0, filter: "blur(8px)", duration: 0.22, ease: "power2.in" }}, {cold_end + 3.4:.3f});
tl.to("#tscrim", {{ opacity: 0, duration: 0.3, ease: "power2.inOut" }}, {cold_end + 3.35:.3f});""")
    if lt_cfg:
        lt = cold_end + (4.6 if title else 1.0)
        add_sfx("whoosh", lt - 0.05, 0.3)
        blocks.append(f'<div id="lt" class="clip" data-start="{lt:.3f}" data-duration="4.2" data-track-index="9">'
                      f'<div class="ltin"><div class="ltdot"></div><div><div class="ltn">{html.escape(lt_cfg.get("name", ""))}</div>'
                      f'<div class="lts">{html.escape(lt_cfg.get("sub", ""))}</div></div></div></div>')
        js.append(f"""tl.fromTo("#lt .ltin", {{ x: -80, opacity: 0 }}, {{ x: 0, opacity: 1, duration: 0.5, ease: "expo.out" }}, {lt:.3f});
tl.to("#lt .ltin", {{ x: -40, opacity: 0, duration: 0.25, ease: "power2.in" }}, {lt + 3.85:.3f});""")
    if ov.get("progress", True):
        ticks_html = "".join(f'<i style="left:{p:.2f}%"></i>' for p in ticks)
        blocks.append(f'<div id="prog" class="clip" data-start="0" data-duration="{base_dur:.3f}" data-track-index="10"><div id="progf"></div>{ticks_html}</div>')
        js.append(f'tl.fromTo("#progf", {{ scaleX: 0 }}, {{ scaleX: 1, duration: {base_dur:.3f}, ease: "none" }}, 0);')
    if end:
        add_sfx("ding", base_dur - 1.6, 0.35)
        blocks.append(f'<div id="endc" class="clip" data-start="{end_start:.3f}" data-duration="{TOTAL - end_start:.3f}" data-track-index="11">'
                      f'<div id="escrim"></div><div id="ebox"><div class="e1">{html.escape(end.get("line", ""))}</div>'
                      f'<div class="e2">{html.escape(end.get("button", ""))}</div><div class="e3">{html.escape(end.get("sub", ""))}</div></div></div>')
        js.append(f"""tl.fromTo("#escrim", {{ opacity: 0 }}, {{ opacity: 0.88, duration: 0.5, ease: "power2.out" }}, {end_start:.3f});
tl.fromTo(".e1", {{ opacity: 0, y: 30 }}, {{ opacity: 1, y: 0, duration: 0.5, ease: "expo.out" }}, {end_start + 0.2:.3f});
tl.fromTo(".e2", {{ opacity: 0, scale: 0.6 }}, {{ opacity: 1, scale: 1, duration: 0.35, ease: "back.out(2)" }}, {end_start + 0.6:.3f});
tl.fromTo(".e3", {{ opacity: 0 }}, {{ opacity: 1, duration: 0.5 }}, {end_start + 1.0:.3f});
tl.to("#escrim", {{ opacity: 1, duration: 0.4 }}, {base_dur - 0.4:.3f});""")

    sfx_html = "\n".join(
        f'<audio id="sfx{k}" class="clip" src="assets/sfx/{n}.wav" data-start="{t:.3f}" data-duration="{d:.3f}" data-volume="{v}" data-track-index="{20 + k % 4}"></audio>'
        for k, (n, t, d, v) in enumerate(sorted(sfx, key=lambda x: x[1])))
    NL = "\n"
    doc = f"""<!doctype html>
<html lang="{prj.lang}">
<head>
<meta charset="UTF-8" />
<meta name="viewport" content="width={W}, height={H}" />
<script src="https://cdn.jsdelivr.net/npm/gsap@3.15.0/dist/gsap.min.js"></script>
<style>
:root {{ --yel:#FFD60A; --red:#FF3B3B; --ink:#fff; --night:#0d0b14; --blu:#2F7BFF; }}
* {{ margin:0; padding:0; box-sizing:border-box; }}
html,body {{ width:{W}px; height:{H}px; overflow:hidden; background:#000; }}
#root {{ position:relative; width:{W}px; height:{H}px; overflow:hidden; font-family:Montserrat, sans-serif; }}
#shk,#cam {{ position:absolute; inset:0; transform-origin:0 0; }}
#base {{ position:absolute; left:0; top:0; width:{W}px; height:{H}px; }}
#caps {{ position:absolute; left:0; top:0; width:{W}px; height:{H}px; pointer-events:none; }}
.grp {{ position:absolute; left:{W // 2 - 500}px; width:1000px; bottom:64px; text-align:center; opacity:0; visibility:hidden;
        font-weight:900; font-size:62px; line-height:1.1; color:#fff; letter-spacing:-0.01em;
        -webkit-text-stroke:11px #000; paint-order:stroke fill; text-shadow:0 6px 18px rgba(0,0,0,.55); }}
.w {{ display:inline-block; margin:0 0.2em; }}
.w.c {{ color:var(--red); }}
.chap {{ position:absolute; left:56px; top:56px; }}
.chin {{ background:rgba(13,11,20,.86); border-left:8px solid var(--yel); padding:16px 30px 18px 24px; border-radius:6px; }}
.chn {{ font-weight:800; font-size:28px; letter-spacing:.18em; color:var(--yel); }}
.cht {{ font-weight:900; font-size:52px; color:#fff; margin-top:2px; }}
.stkwrap {{ position:absolute; text-align:center; }}
.stk {{ display:inline-block; transform:rotate(var(--r)); font-weight:900; font-size:76px; padding:10px 34px 14px;
        border:6px solid #000; box-shadow:10px 10px 0 #000; letter-spacing:-0.01em; }}
.stk.yel {{ background:var(--yel); color:#000; }}
.stk.red {{ background:var(--red); color:#fff; }}
.stk.wht {{ background:#fff; color:#000; }}
.stk.blu {{ background:var(--blu); color:#fff; }}
.stamp {{ position:absolute; left:0; right:0; top:330px; text-align:center; }}
.stampin {{ display:inline-block; transform:rotate(-8deg); font-weight:900; font-size:150px; color:var(--red);
            border:14px solid var(--red); padding:4px 40px 10px; border-radius:18px; background:rgba(0,0,0,.25);
            text-shadow:0 0 2px #000; letter-spacing:.02em; }}
.chatb {{ position:absolute; left:0; right:0; top:96px; text-align:center; }}
.chatb span {{ display:inline-block; font-weight:900; font-size:40px; letter-spacing:.2em; color:#000; background:var(--yel);
              padding:8px 26px 10px 34px; border-radius:40px; }}
#title {{ position:absolute; inset:0; }}
#tscrim {{ position:absolute; inset:0; opacity:0; background:radial-gradient(ellipse at center, rgba(5,4,10,.72) 0%, rgba(5,4,10,.92) 70%); }}
#tbox {{ position:absolute; left:0; right:0; top:330px; text-align:center; }}
.tl1 {{ font-weight:900; font-size:118px; color:#fff; letter-spacing:-0.02em; line-height:1; }}
.tl2 {{ font-weight:900; font-size:150px; color:var(--yel); letter-spacing:-0.02em; line-height:1.05; }}
.tsub {{ margin-top:26px; font-weight:700; font-size:30px; letter-spacing:.32em; color:rgba(255,255,255,.75); }}
.tw {{ display:inline-block; }}
#lt {{ position:absolute; left:56px; bottom:250px; }}
.ltin {{ display:flex; align-items:center; gap:18px; background:rgba(13,11,20,.86); padding:14px 28px 16px 18px; border-radius:60px; }}
.ltdot {{ width:22px; height:22px; border-radius:50%; background:var(--red); }}
.ltn {{ font-weight:900; font-size:40px; color:#fff; }}
.lts {{ font-weight:600; font-size:28px; color:rgba(255,255,255,.7); letter-spacing:.08em; }}
#prog {{ position:absolute; left:0; right:0; bottom:0; height:7px; background:rgba(0,0,0,.45); }}
#progf {{ position:absolute; left:0; top:0; bottom:0; width:100%; background:var(--yel); transform-origin:0 0; transform:scaleX(0); }}
#prog i {{ position:absolute; top:0; bottom:0; width:4px; margin-left:-2px; background:#000; }}
#endc {{ position:absolute; inset:0; }}
#escrim {{ position:absolute; inset:0; background:var(--night); }}
#ebox {{ position:absolute; left:0; right:0; top:300px; text-align:center; }}
.e1 {{ font-weight:900; font-size:110px; color:#fff; letter-spacing:-0.02em; }}
.e2 {{ display:inline-block; margin-top:40px; font-weight:900; font-size:54px; color:#fff; background:var(--red);
       padding:18px 54px 22px; border-radius:16px; letter-spacing:.06em; }}
.e3 {{ margin-top:46px; font-weight:600; font-size:30px; color:rgba(255,255,255,.55); letter-spacing:.14em; }}
</style>
</head>
<body>
<div id="root" data-composition-id="main" data-start="0" data-duration="{TOTAL}" data-width="{W}" data-height="{H}">
  <div id="shk"><div id="cam">
    <video id="base" class="clip" src="assets/base.mp4" data-start="0" data-duration="{base_dur:.3f}" data-has-audio="true" data-track-index="0"></video>
  </div></div>

  <div id="caps" class="clip" data-start="0" data-duration="{TOTAL}" data-track-index="3" data-track-kind="captions">
{NL.join(cap_html)}
  </div>

{NL.join(chap_html)}
{NL.join(ov_html)}
{NL.join(blocks)}

{sfx_html}
</div>
<script>
const tl = gsap.timeline({{ paused: true }});
function cg(i, a, b, ws) {{
  const g = "#g" + i;
  tl.set(g, {{ visibility: "visible" }}, a);
  tl.fromTo(g, {{ opacity: 0, y: 14, scale: 0.94 }}, {{ opacity: 1, y: 0, scale: 1, duration: 0.12, ease: "power3.out" }}, a);
  ws.forEach((t, j) => {{
    const w = g + "w" + j;
    const base = document.querySelector(w).classList.contains("c") ? "#FF3B3B" : "#FFFFFF";
    tl.set(w, {{ color: "#FFD60A" }}, t);
    tl.fromTo(w, {{ scale: 1.14 }}, {{ scale: 1, duration: 0.16, ease: "power2.out" }}, t);
    const nt = j + 1 < ws.length ? ws[j + 1] : b;
    tl.set(w, {{ color: base }}, nt);
  }});
  tl.to(g, {{ opacity: 0, duration: 0.08, ease: "power2.in" }}, b - 0.08);
  tl.set(g, {{ opacity: 0, visibility: "hidden" }}, b);
}}
{NL.join(cap_js)}
{NL.join(js)}
{NL.join(ev_js)}
window.__timelines = window.__timelines || {{}};
window.__timelines["main"] = tl;
</script>
</body>
</html>
"""
    with open(os.path.join(hf, "index.html"), "w", **UTF) as f:
        f.write(doc)
    print(f"тривалість {TOTAL:.1f} с, холодний старт {cold_end:.2f} с, груп субтитрів {len(groups)}, "
          f"ефектів {len(sfx)}, стікерів і штампів {stk[0]}")
    print(f"далі в теці {hf}: npx hyperframes check, потім npx hyperframes render --fps {round(prj.fps)}")


def main(argv):
    if len(argv) < 4:
        die("приклад: python -m montage overlays work/s1 work/s1/out work/s1/overlays.json work/s1/hf")
    prj = Project(argv[0])
    hf = os.path.abspath(argv[3])
    if not os.path.isdir(hf):
        die(f"немає теки {hf}. Створи проєкт: npx hyperframes init {os.path.basename(hf)} --non-interactive")
    build(prj, os.path.abspath(argv[1]), load(argv[2]), hf)


if __name__ == "__main__":
    main(sys.argv[1:])
