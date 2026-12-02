"""sfx — синтезує звукові ефекти з нуля (без завантажень і ліцензій).

python -m montage sfx <тека>

  whoosh  — свист під плавний зум і появу плашки розділу
  pop     — «бульк» під появу стікера
  hit     — низький удар під тряску й титр
  scratch — скретч платівки перед розв'язкою жарту
  ding    — дзвіночок
  riser   — наростання перед титром
"""
import os, sys, wave
import numpy as np

SR = 48000
DUR = {"whoosh": 0.6, "pop": 0.12, "hit": 0.5, "scratch": 0.6, "ding": 1.0, "riser": 1.2}


def make(outdir):
    os.makedirs(outdir, exist_ok=True)
    rng = np.random.default_rng(7)

    def save(name, x):
        x = x / (np.abs(x).max() + 1e-9) * 0.8
        st = np.stack([x, x], 1)
        w = wave.open(os.path.join(outdir, f"{name}.wav"), "w")
        w.setnchannels(2); w.setsampwidth(2); w.setframerate(SR)
        w.writeframes((st * 32767).astype(np.int16).tobytes()); w.close()

    def band(noise, f_lo, f_hi):
        F = np.fft.rfft(noise); fr = np.fft.rfftfreq(len(noise), 1 / SR)
        F[(fr < f_lo) | (fr > f_hi)] = 0
        return np.fft.irfft(F, len(noise))

    def sweep_noise(dur, f0, f1, env):
        n = int(dur * SR); x = np.zeros(n); hop = 1024
        noise = rng.standard_normal(n + 4096)
        for i in range(0, n, hop):
            c = f0 + (f1 - f0) * (i / n)
            seg = band(noise[i:i + 4096], c * 0.6, c * 1.6)[:hop]
            x[i:i + hop] = seg[:len(x[i:i + hop])]
        return x * env(np.linspace(0, 1, n))

    save("whoosh", sweep_noise(0.55, 400, 3500, lambda t: np.sin(np.pi * t) ** 2))
    t = np.arange(int(0.09 * SR)) / SR
    f = 500 + 900 * (t / t[-1])
    save("pop", np.sin(2 * np.pi * np.cumsum(f) / SR) * np.exp(-t * 45))
    t = np.arange(int(0.5 * SR)) / SR
    hit = np.sin(2 * np.pi * (70 + 60 * np.exp(-t * 30)) * t) * np.exp(-t * 7)
    hit[:400] += rng.standard_normal(400) * np.linspace(1, 0, 400) * 0.6
    save("hit", hit)
    n = int(0.6 * SR); t = np.arange(n) / SR
    noise = rng.standard_normal(n)
    lfo = 0.5 + 0.5 * np.sin(2 * np.pi * 7 * t)
    s = np.zeros(n); hop = 512
    for i in range(0, n, hop):
        c = 600 + 2200 * lfo[i]
        src = noise[i:i + 2048] if i + 2048 <= n else np.pad(noise[i:], (0, 2048 - (n - i)))
        s[i:i + hop] = band(src, c * 0.7, c * 1.4)[:len(s[i:i + hop])]
    save("scratch", s * np.minimum(1, (0.6 - t) * 6) * np.minimum(1, t * 40))
    t = np.arange(int(1.0 * SR)) / SR
    save("ding", (np.sin(2 * np.pi * 1320 * t) + 0.4 * np.sin(2 * np.pi * 2640 * t)
                  + 0.2 * np.sin(2 * np.pi * 3960 * t)) * np.exp(-t * 4))
    save("riser", sweep_noise(1.2, 300, 6000, lambda t: t ** 2 * (1 - np.clip((t - 0.95) * 20, 0, 1))))


def main(argv):
    if not argv:
        sys.exit("приклад: python -m montage sfx work/stream1/hf/assets/sfx")
    make(argv[0])
    print("ефекти готові:", ", ".join(DUR))


if __name__ == "__main__":
    main(sys.argv[1:])
