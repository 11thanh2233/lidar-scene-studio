"""Sinh trang hoạt họa tiến độ LiDAR Scene Studio. Chấm điểm và toạ độ hình được tính ở đây để khỏi gõ tay."""
import math
import random
from pathlib import Path

OUT = Path(__file__).with_name("tien-do.html")
random.seed(7)

# ---------------------------------------------------------------- hình 1: B0 và P1 (nhìn từ trên xuống)
EGO = (170, 180)
SRC = (95, 130)  # toạ độ cũ của vật nguồn, rơi vào toà nhà A ở scene mới
R = math.dist(EGO, SRC)
A0 = math.degrees(math.atan2(SRC[1] - EGO[1], SRC[0] - EGO[0])) % 360
TRY1, FINAL = 110.0, 360 - A0  # góc thử 1 (rơi vào toà nhà B), góc cuối (nằm trên đường ngang)


def obj(cls=""):
    """Hộp + điểm của vật nguồn tại toạ độ cũ. Điểm nằm ở mặt quay về cảm biến."""
    nx, ny = (EGO[0] - SRC[0]) / R, (EGO[1] - SRC[1]) / R
    tx, ty = -ny, nx
    dots = [(SRC[0] + 4.5 * nx + t * tx, SRC[1] + 4.5 * ny + t * ty) for t in (-9, -6, -3, 0, 3, 6, 9)]
    dots += [(SRC[0] + 1 * nx + t * tx, SRC[1] + 1 * ny + t * ty) for t in (-10.5, 10.5)]
    ang = math.degrees(math.atan2(ty, tx))
    box = f'<rect class="box {cls}" x="{SRC[0] - 12}" y="{SRC[1] - 5.5}" width="24" height="11" transform="rotate({ang:.1f} {SRC[0]} {SRC[1]})"/>'
    return box, "".join(f'<circle class="opt {cls}" cx="{x:.1f}" cy="{y:.1f}" r="1.5"/>' for x, y in dots)


def scene(uid):
    rings = "".join(f'<circle class="ring" cx="{EGO[0]}" cy="{EGO[1]}" r="{r}"/>' for r in (28, 50, 72, 94, 118, 142))
    bld = [(18, 30, 90, 120, "A"), (232, 30, 90, 110, "B"), (232, 220, 90, 65, ""), (18, 190, 90, 95, "")]
    blds = "".join(f'<rect class="bld" x="{x}" y="{y}" width="{w}" height="{h}"/>' for x, y, w, h, _ in bld)
    return f'''<defs><clipPath id="clip{uid}"><rect width="340" height="300" rx="6"/></clipPath>
<marker id="arr{uid}" viewBox="0 0 8 8" refX="7" refY="4" markerWidth="7" markerHeight="7" orient="auto"><path class="arrhead" d="M0 0 8 4 0 8z"/></marker></defs>
<g clip-path="url(#clip{uid})">
<rect class="ground" width="340" height="300"/>
<rect class="road" x="125" width="90" height="300"/><rect class="road" x="215" y="158" width="125" height="44"/>
{rings}{blds}
<text class="lbl" x="63" y="52" text-anchor="middle">toà nhà</text><text class="lbl" x="277" y="52" text-anchor="middle">toà nhà</text>
<text class="lbl" x="170" y="292" text-anchor="middle">mặt đường</text>
<rect class="veh" x="164" y="78" width="12" height="24"/><rect class="veh" x="141" y="236" width="12" height="24"/>
<path class="ego" d="M{EGO[0]} {EGO[1] - 7} l6 13 h-12z"/><text class="lbl" x="{EGO[0] + 10}" y="{EGO[1] + 5}">cảm biến</text>
'''


box_s, dots_s = obj()
box_g, _ = obj("ghost")
fx, fy = EGO[0] + R, EGO[1]
fig_b0 = f'''<svg viewBox="0 0 340 300" role="img" aria-label="Baseline B0 dán vật ở đúng toạ độ cũ, trong scene mới chỗ đó là một toà nhà">
{scene("a")}
<g class="drop">{box_s.replace('class="box "', 'class="box b0"')}{dots_s.replace('opt ', 'opt b0')}</g>
<text class="mark b0mark" x="{SRC[0]}" y="{SRC[1] - 16}" text-anchor="middle">✗ nằm trong toà nhà</text>
<text class="lbl b0mark" x="{SRC[0]}" y="{SRC[1] + 24}" text-anchor="middle">không có bóng che</text>
</g></svg>'''
fig_p1 = f'''<svg viewBox="0 0 340 300" role="img" aria-label="Pilot P1 xoay vật quanh cảm biến, bỏ góc rơi vào toà nhà, dừng ở góc nằm trên mặt đường và xoá điểm trong bóng che">
{scene("b")}
<polygon class="shadow after" points="{fx + 13:.0f},167 340,159 340,201 {fx + 13:.0f},193"/>
<text class="lbl after" x="{fx + 44:.0f}" y="184" text-anchor="middle">bóng che</text>
<path class="arc" d="M{SRC[0]} {SRC[1]} A{R:.2f} {R:.2f} 0 0 1 {fx - 16:.1f} {fy - 6}" marker-end="url(#arrb)"/>
{box_g}
<text class="lbl" x="{SRC[0]}" y="{SRC[1] - 14}" text-anchor="middle">toạ độ cũ</text>
<g transform="rotate({TRY1} {EGO[0]} {EGO[1]})">{box_g}</g>
<text class="mark try1" x="277" y="112" text-anchor="middle">✗ trong toà nhà</text>
<g class="spin">{box_s.replace('class="box "', 'class="box p1"')}{dots_s.replace('opt ', 'opt p1')}</g>
<text class="mark after" x="{fx + 4:.0f}" y="152" text-anchor="middle">✓ trên mặt đường</text>
</g></svg>'''

# ---------------------------------------------------------------- hình 2: tia LiDAR 32 tia chạm mặt đường ở đâu
X = lambda m: 60 + 10.5 * m
H = 1.84
hits = [H / math.tan(math.radians(a)) for a in (12.67, 11.33, 10.0, 8.67, 7.33, 6.0, 4.67, 3.33, 2.0)]
beams = ""
for i, m in enumerate(hits):
    far = m > 40
    beams += (f'<line class="beam{" weak" if far else ""}" style="--i:{i}" pathLength="1" x1="60" y1="100" x2="{X(m):.1f}" y2="170"/>'
              f'<circle class="hit{" weak" if far else ""}" style="--i:{i}" cx="{X(m):.1f}" cy="170" r="3"/>')
ticks = "".join(f'<line class="tick" x1="{X(m)}" y1="170" x2="{X(m)}" y2="175"/><text class="lbl" x="{X(m)}" y="188" text-anchor="middle">{m} m</text>' for m in range(0, 61, 10))
dist = (8, 16, 20, 25, 30, 40, 50)
lidar_only = (1.0, 0.86, 0.64, 0.22, 0.03, 0.0, 0.0)
with_map = (0.99, 0.96, 0.92, 0.80, 0.77, 0.59, 0.55)
CY = lambda v: 322 - 70 * v


def series(vals, cls, name):
    pts = " ".join(f"{X(m):.1f},{CY(v):.1f}" for m, v in zip(dist, vals))
    dots = "".join(f'<circle class="dot {cls}" cx="{X(m):.1f}" cy="{CY(v):.1f}" r="4.5"><title>{name}, {m} m: {v:.0%}</title></circle>' for m, v in zip(dist, vals))
    return f'<polyline class="ln {cls}" points="{pts}"/>{dots}'


cols = (series(lidar_only, "s-lidar", "Chỉ tia LiDAR") + series(with_map, "s-map", "Dùng bản đồ")
        + f'<text class="val" x="{X(30):.0f}" y="{CY(0.77) - 9:.0f}" text-anchor="middle">77%</text>'
        + f'<text class="val" x="{X(30):.0f}" y="{CY(0.03) - 9:.0f}" text-anchor="middle">3%</text>'
        + f'<text class="val" x="{X(8):.0f}" y="{CY(1.0) - 9:.0f}" text-anchor="middle">100%</text>'
        + f'<text class="val" x="{X(50) + 10:.0f}" y="{CY(0.55) + 4:.0f}">55% · dùng bản đồ</text>'
        + f'<text class="val" x="{X(50) + 10:.0f}" y="{CY(0.0) - 5:.0f}">0% · chỉ tia LiDAR</text>')
fig_beam = f'''<svg viewBox="0 66 720 268" role="img" aria-label="LiDAR 32 tia chỉ chạm mặt đường tới khoảng 32 mét nên chỉ dùng tia thì ở 30 mét còn xác nhận được 3% vị trí; dùng bản đồ đường thì con số đó là 77%">
<defs><pattern id="hatch" width="8" height="8" patternUnits="userSpaceOnUse" patternTransform="rotate(45)"><line class="hatchline" x1="0" y1="0" x2="0" y2="8"/></pattern></defs>
<rect x="{X(hits[-2]) + 6:.0f}" y="150" width="{X(60) - X(hits[-2]) - 6:.0f}" height="20" fill="url(#hatch)"/>
<text class="lbl" x="{X(60)}" y="206" text-anchor="end">ngoài 32 m không tia nào xác nhận được mặt đường</text>
<text class="lbl" x="{X(60)}" y="221" text-anchor="end">tia −2° chạm đất ở 53 m nhưng hiếm khi phản hồi</text>
<line class="axis" x1="40" y1="170" x2="{X(60)}" y2="170"/>{ticks}
{beams}
<rect class="sensor" x="50" y="92" width="20" height="14" rx="3"/><line class="axis" x1="60" y1="106" x2="60" y2="170"/>
<text class="lbl" x="60" y="84" text-anchor="middle">LiDAR cao 1,84 m</text>
<text class="lbl" x="40" y="222">Tỉ lệ vị trí trên làn xe đang chạy được checker nhận là mặt đường</text>
<line class="axis" x1="40" y1="322" x2="{X(60)}" y2="322"/>{cols}
</svg>'''

# ---------------------------------------------------------------- hình 3: bỏ điểm đều và sương
PX = lambda m: 16 + 5.2 * m
bg = []
for k in range(150):
    m = 3 + 57 * random.random() ** 1.5
    y = 70 + (random.random() - 0.5) * 104 * (0.3 + 0.7 * m / 60)
    bg.append((m, y, random.random()))
cars = [(8, 20), (25, 10), (50, 6)]


def strip(kind):
    out = []
    for k, (m, y, u) in enumerate(bg):
        if any(abs(m - cm) < 2.6 and abs(y - 70) < 9 for cm, _ in cars):
            continue
        lost = (k % 2 == 0) if kind == "naive" else m > 24 + 24 * u
        out.append(f'<circle class="pt{" lost" if lost else ""}" cx="{PX(m):.1f}" cy="{y:.1f}" r="1.4"/>')
    for ci, (cm, n) in enumerate(cars):
        keep = {"naive": [10, 5, 3], "fog": [20, 9, 0]}[kind][ci]
        cx = PX(cm)
        for j in range(n):
            lost = (j % 2 == 1) if kind == "naive" else j >= keep
            if kind == "naive" and ci == 2:
                lost = j >= 3
            px, py = cx - 9 + (j % 5) * 4.5, 64 + (j // 5) * 3.6 + (1.5 if n <= 6 else 0)
            out.append(f'<circle class="opt p1{" lost" if lost else ""}" cx="{px:.1f}" cy="{py:.1f}" r="1.5"/>')
        dead = keep < 5
        out.append(f'<rect class="box {"dead" if dead else "p1"}" x="{cx - 12:.1f}" y="60" width="24" height="20"/>')
        txt = f"✓ còn {keep} điểm" if not dead else (f"✗ còn {keep} điểm" if keep else "✗ 0 điểm, bỏ nhãn")
        out.append(f'<text class="mark verdict" x="{min(cx, 300):.1f}" y="{50 if ci != 1 else 98}" text-anchor="middle">{txt}</text>')
    if kind == "fog":
        for _ in range(9):
            m = 1.5 + 6 * random.random()
            out.append(f'<circle class="clutter" cx="{PX(m):.1f}" cy="{70 + (random.random() - 0.5) * 40:.1f}" r="1.6"/>')
        out.append('<text class="lbl verdict" x="34" y="112">điểm tán xạ gần cảm biến</text>')
    ticks = "".join(f'<text class="lbl" x="{PX(m):.0f}" y="140" text-anchor="middle">{m} m</text>' for m in (0, 20, 40, 60))
    label = {"naive": "Bỏ ngẫu nhiên đều 50% số điểm: điểm mất rải khắp nơi, vật ở gần cũng mất một nửa số điểm",
             "fog": "Sương tầm nhìn 50 mét: vật ở gần giữ nguyên điểm, vật ở xa mất hết điểm và nhãn bị bỏ"}[kind]
    return f'''<svg viewBox="0 0 340 146" role="img" aria-label="{label}">
<rect class="ground" width="340" height="146" rx="6"/><line class="axis" x1="16" y1="126" x2="328" y2="126"/>{ticks}
<path class="ego" d="M10 63 l13 7 -13 7z"/>{"".join(out)}</svg>'''


RX = lambda m: 50 + 11 * m           # khoảng cách (m) -> x
RY = lambda v: 200 - 150 * v         # tỉ lệ còn lại -> y
r_mid = [2.5 + 5 * i for i in range(10)]
r_real = [1.0, 0.94, 0.61, 0.45, 0.37, 0.31, 0.39, 0.50, 0.59, 0.71]
r_sim = [1.01, 0.96, 0.60, 0.41, 0.33, 0.33, 0.44, 0.56, 0.71, 0.86]
r_naive = [0.70, 0.70, 0.70, 0.70, 0.70, 0.70, 0.69, 0.67, 0.65, 0.57]


def rline(vals, cls, name):
    pts = " ".join(f"{RX(m):.1f},{RY(v):.1f}" for m, v in zip(r_mid, vals))
    dots = "".join(f'<circle class="dot {cls}" cx="{RX(m):.1f}" cy="{RY(v):.1f}" r="4.5"><title>{name}, {m - 2.5:.0f}–{m + 2.5:.0f} m: còn {v:.0%}</title></circle>' for m, v in zip(r_mid, vals))
    return f'<polyline class="ln {cls}" points="{pts}"/>{dots}'


fig_rain = f'''<svg viewBox="0 0 720 240" role="img" aria-label="Số điểm mặt đất còn lại trong mưa so với trời khô theo khoảng cách: mưa thật giảm còn 31% ở 25 đến 30 mét, mô phỏng đã hiệu chỉnh bám sát đường đó, bỏ đều 30% thì phẳng ở 70%">
<line class="axis" x1="50" y1="200" x2="{RX(50)}" y2="200"/>
{"".join(f'<line class="grid" x1="50" y1="{RY(v)}" x2="{RX(50)}" y2="{RY(v)}"/><text class="lbl" x="44" y="{RY(v) + 4}" text-anchor="end">{v:.0%}</text>' for v in (0.25, 0.5, 0.75, 1.0))}
{"".join(f'<text class="lbl" x="{RX(m)}" y="216" text-anchor="middle">{m} m</text>' for m in range(0, 51, 10))}
{rline(r_naive, "s-lidar", "Bỏ đều 30%")}{rline(r_sim, "s-map", "Mưa mô phỏng")}{rline(r_real, "s-real", "Mưa thật")}
<text class="val" x="{RX(47.5) + 10:.0f}" y="{RY(0.86) + 4:.0f}">mô phỏng</text>
<text class="val" x="{RX(47.5) + 10:.0f}" y="{RY(0.71) + 4:.0f}">mưa thật</text>
<text class="val" x="{RX(47.5) + 10:.0f}" y="{RY(0.57) + 4:.0f}">bỏ đều 30%</text>
<text class="val" x="{RX(27.5):.0f}" y="{RY(0.31) + 18:.0f}" text-anchor="middle">31%</text>
<text class="lbl" x="50" y="20">Điểm mặt đất còn lại so với trời khô</text>
</svg>'''


def bars(rows, vmax, unit=""):
    """rows: (nhãn, giá trị, lớp màu, chữ hiển thị)"""
    return "".join(f'<div class="bar"><span class="bar-l">{l}</span><span class="track" title="{l}: {t}"><i class="{c}" style="--v:{v / vmax:.4f}"></i></span>'
                   f'<span class="bar-v">{t}</span></div>' for l, v, c, t in rows)


valid = bars([("nuScenes · B0", 9 / 404, "b0", "9/404 = 2%"), ("nuScenes · P1", 1, "p1", "404/404 = 100%"),
              ("VinFast · B0", 3 / 24, "b0", "3/24 = 12%"), ("VinFast · P1", 1, "p1", "24/24 = 100%")], 1)
balance = bars([("trailer", 58, "real", "58"), ("", 129, "p1", "129"),
                ("construction_vehicle", 164, "real", "164"), ("", 261, "p1", "261"),
                ("bicycle", 189, "real", "189"), ("", 331, "p1", "331"),
                ("motorcycle", 407, "real", "407"), ("", 557, "p1", "557")], 620)
offroad = bars([("Xe thật trong nuScenes", 0.10, "real", "754/7.246 = 10%"), ("Xe do B0 chèn", 0.52, "b0", "338/644 = 52%"),
                ("Xe do P1 chèn", 0.0, "p1", "0/515 = 0%")], 1)

HTML = f'''<title>Tiến độ LiDAR Scene Studio</title>
<meta name="claude:viewport-fit-sides" content="cover">
<link rel="stylesheet" href="https://fonts.googleapis.com/css2?family=Be+Vietnam+Pro:wght@400;500;600;700&family=IBM+Plex+Mono:wght@400;500&display=swap">
<style>
/* Bố cục: một cột đọc 44rem, hình minh hoạ rộng tới 60rem. Mọi hình đủ nghĩa khi đứng yên; hoạt họa là lớp thêm, bật tắt bằng data-motion. */
:root {{
  --bg: #f4f7f8; --surface: #ffffff; --fg: #101a1f; --muted: #52626a; --line: #cdd7dc;
  --b0: #eb6834; --p1: #2a78d6; --road: #e2e9ed; --bld: #eef2f4; --pt: #71808a;
  --font-body: "Be Vietnam Pro", system-ui, -apple-system, "Segoe UI", sans-serif;
  --font-data: "IBM Plex Mono", ui-monospace, "SF Mono", Menlo, monospace;
}}
@media (prefers-color-scheme: dark) {{ :root:not([data-theme="light"]) {{
  --bg: #11171a; --surface: #192125; --fg: #edf2f4; --muted: #a7b5bc; --line: #35434a;
  --b0: #e8703f; --p1: #4a94ea; --road: #232e33; --bld: #151c1f; --pt: #8a99a1; color-scheme: dark }} }}
:root[data-theme="dark"] {{
  --bg: #11171a; --surface: #192125; --fg: #edf2f4; --muted: #a7b5bc; --line: #35434a;
  --b0: #e8703f; --p1: #4a94ea; --road: #232e33; --bld: #151c1f; --pt: #8a99a1; color-scheme: dark }}
body {{ background: var(--bg); color: var(--fg); font: 400 1rem/1.62 var(--font-body); }}
.wrap {{ max-width: 60rem; margin-inline: auto; padding-block: 2.5rem 6rem; display: grid; gap: 3.5rem;
  padding-left: max(16px, env(safe-area-inset-left, 0px)); padding-right: max(16px, env(safe-area-inset-right, 0px)); }}
section, header {{ display: grid; gap: 1rem; min-width: 0; }}
h1 {{ font-size: clamp(1.6rem, 4vw, 2.3rem); line-height: 1.2; font-weight: 700; margin: 0; text-wrap: balance; max-width: 22em; }}
h2 {{ font-size: 1.35rem; line-height: 1.3; font-weight: 600; margin: 0; text-wrap: balance; }}
h3 {{ font-size: 1rem; font-weight: 600; margin: 0; }}
p, ul, ol {{ margin: 0; }}
.prose {{ max-width: 44rem; display: grid; gap: .8rem; }}
.eyebrow {{ font: 500 .78rem/1.4 var(--font-data); letter-spacing: .06em; text-transform: uppercase; color: var(--muted); }}
.muted {{ color: var(--muted); }}
code {{ font: 400 .88em var(--font-data); background: var(--road); padding: .1em .35em; border-radius: .25rem; overflow-wrap: anywhere; }}
strong {{ font-weight: 600; }}

/* đường ray tiến độ */
.rail {{ list-style: none; padding: 0; display: grid; max-width: 46rem; }}
.rail li {{ display: grid; grid-template-columns: 1.5rem minmax(0, 1fr); column-gap: .9rem; position: relative; padding-block-end: 1.1rem; }}
.rail li::before {{ content: ""; inline-size: .9rem; block-size: .9rem; border-radius: 50%; margin: .38rem auto 0; border: 2px solid var(--p1); background: var(--p1); box-sizing: border-box; z-index: 1; }}
.rail li::after {{ content: ""; position: absolute; inset-inline-start: calc(.75rem - 1px); inset-block: 1.1rem -.4rem; border-inline-start: 2px solid var(--p1); }}
.rail li.todo::before {{ background: var(--bg); border-color: var(--muted); }}
.rail li.todo::after, .rail li.last-done::after {{ border-inline-start: 2px dashed var(--muted); }}
.rail li:last-child::after {{ display: none; }}
.rail .split {{ grid-column: 2; font: 500 .78rem/1.4 var(--font-data); letter-spacing: .06em; text-transform: uppercase; color: var(--muted); padding-block: .2rem .6rem; }}
.rail li.gap {{ padding-block-end: 0; }}
.rail li.gap::before {{ visibility: hidden; }}
.rail li.gap::after {{ inset-block: 0 -.4rem; border-inline-start: 2px dashed var(--muted); }}
.rail p {{ color: var(--muted); font-size: .94rem; }}

/* hình */
figure {{ margin: 0; display: grid; gap: .75rem; min-width: 0; }}
figcaption {{ color: var(--muted); font-size: .92rem; max-width: 44rem; }}
.pair {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(min(100%, 17rem), 1fr)); gap: 1rem; }}
.pair > div {{ display: grid; gap: .4rem; min-width: 0; }}
.tag {{ display: flex; align-items: center; gap: .5rem; font-weight: 600; font-size: .95rem; }}
.tag i {{ inline-size: .8rem; block-size: .8rem; border-radius: 2px; }}
.tag i.b0, .track i.b0 {{ background: var(--b0); }} .tag i.p1, .track i.p1 {{ background: var(--p1); }} .tag i.real, .track i.real {{ background: var(--pt); }}
svg {{ display: block; max-width: 100%; height: auto; }}
.scroll {{ overflow-x: auto; }}
.scroll, .tablewrap, .pair, .bars, figure > * {{ min-width: 0; max-width: 100%; }}
.scroll svg {{ min-width: 36rem; }}
svg text {{ font-family: var(--font-body); }}
.ground {{ fill: var(--surface); stroke: var(--line); }}
.road {{ fill: var(--road); }} .bld {{ fill: var(--bld); stroke: var(--line); }}
.ring {{ fill: none; stroke: var(--pt); stroke-width: 1.6; stroke-dasharray: .1 5; stroke-linecap: round; }}
.veh {{ fill: none; stroke: var(--muted); stroke-width: 1.2; }}
.ego, .sensor {{ fill: var(--fg); }}
.lbl {{ fill: var(--muted); font-size: 10.5px; }}
.mark {{ fill: var(--fg); font-size: 11.5px; font-weight: 600; paint-order: stroke; stroke: var(--surface); stroke-width: 3px; stroke-linejoin: round; }}
.val {{ fill: var(--fg); font: 500 11px var(--font-data); }}
.box {{ fill: none; stroke-width: 1.8; stroke: var(--fg); }}
.box.b0 {{ stroke: var(--b0); }} .box.p1 {{ stroke: var(--p1); }}
.box.ghost {{ stroke: var(--muted); stroke-width: 1.2; stroke-dasharray: 3 3; }}
.box.dead {{ stroke: var(--muted); stroke-dasharray: 3 3; stroke-width: 1.2; }}
.opt.b0 {{ fill: var(--b0); }} .opt.p1 {{ fill: var(--p1); }}
.pt {{ fill: var(--pt); }}
.clutter {{ fill: none; stroke: var(--b0); stroke-width: 1.2; }}
.arc {{ fill: none; stroke: var(--muted); stroke-width: 1.2; stroke-dasharray: 4 4; }}
.arrhead {{ fill: var(--muted); }}
.shadow {{ fill: var(--road); }}
.axis, .tick {{ stroke: var(--muted); stroke-width: 1; }}
.beam {{ stroke: var(--p1); stroke-width: 1.6; stroke-dasharray: 1; stroke-dashoffset: 0; }}
.beam.weak {{ stroke: var(--muted); stroke-dasharray: .02 .03; }}
.hit {{ fill: var(--p1); }} .hit.weak {{ fill: none; stroke: var(--muted); }}
.hatchline {{ stroke: var(--line); stroke-width: 3; }}
.ln {{ fill: none; stroke-width: 2; }} .ln.s-map {{ stroke: var(--p1); }} .ln.s-lidar {{ stroke: var(--pt); }}
.dot {{ stroke: var(--bg); stroke-width: 2; }} .dot.s-map {{ fill: var(--p1); }} .dot.s-lidar {{ fill: var(--pt); }}
.ln.s-real {{ stroke: var(--b0); }} .dot.s-real {{ fill: var(--b0); }} .grid {{ stroke: var(--line); stroke-width: 1; }}
.spin {{ transform-origin: {EGO[0]}px {EGO[1]}px; transform: rotate({FINAL:.2f}deg); }}
.drop {{ transform-box: fill-box; transform-origin: center; }}
.lost {{ opacity: .1; }}

/* cột ngang */
.bars {{ display: grid; gap: 2px; max-width: 44rem; }}
.bar {{ display: grid; grid-template-columns: minmax(0, 11rem) minmax(0, 1fr) minmax(0, 8.5rem); gap: .6rem; align-items: center; font-size: .9rem; }}
.bar-l {{ color: var(--muted); overflow-wrap: anywhere; }}
.bar-v {{ font: 500 .85rem var(--font-data); font-variant-numeric: tabular-nums; }}
.track {{ display: block; block-size: .8rem; }}
.track i {{ display: block; block-size: 100%; inline-size: max(calc(var(--v) * 100%), 3px); border-radius: 0 4px 4px 0; transform-origin: left center; }}
.legend {{ display: flex; flex-wrap: wrap; gap: .4rem 1.2rem; font-size: .88rem; color: var(--muted); }}
.legend span {{ display: flex; align-items: center; gap: .4rem; }}
.legend i {{ inline-size: .75rem; block-size: .75rem; border-radius: 2px; }}
.legend i.b0 {{ background: var(--b0); }} .legend i.p1 {{ background: var(--p1); }} .legend i.real {{ background: var(--pt); }}
@media (max-width: 34rem) {{ .bar {{ grid-template-columns: minmax(0, 1fr) minmax(0, 7.5rem); }} .bar-l {{ grid-column: 1 / -1; }} .bar-l:empty {{ display: none; }} }}

.note {{ border-inline-start: 3px solid var(--b0); padding: .2rem 0 .2rem 1rem; max-width: 44rem; display: grid; gap: .5rem; }}
.tablewrap {{ overflow-x: auto; }}
table {{ border-collapse: collapse; font-size: .9rem; min-width: 30rem; }}
th, td {{ padding: .45rem .8rem; text-align: right; border-block-end: 1px solid var(--line); font-variant-numeric: tabular-nums; }}
th:first-child, td:first-child {{ text-align: left; }}
th {{ font-weight: 500; color: var(--muted); font-size: .84rem; }}
td:not(:first-child) {{ font-family: var(--font-data); }}
td.zero {{ font-weight: 600; }}

.next {{ display: grid; gap: 1.5rem; padding: 0; list-style: none; counter-reset: n; max-width: 46rem; }}
.next li {{ display: grid; grid-template-columns: 2rem minmax(0, 1fr); column-gap: .8rem; row-gap: .35rem; counter-increment: n; }}
.next li::before {{ content: counter(n); font: 500 1.1rem var(--font-data); color: var(--muted); grid-row: 1 / span 4; }}
.next li > * {{ grid-column: 2; }}
.next dl {{ display: grid; grid-template-columns: max-content minmax(0, 1fr); gap: .15rem .9rem; margin: 0; font-size: .93rem; }}
.next dt {{ color: var(--muted); }} .next dd {{ margin: 0; }}

#motion-toggle {{ position: fixed; z-index: 5; inset-block-end: calc(16px + env(safe-area-inset-bottom, 0px)); inset-inline-end: calc(16px + env(safe-area-inset-right, 0px));
  font: 500 .9rem var(--font-body); min-block-size: 44px; padding: 0 1rem; border-radius: 999px; border: 1px solid var(--line); background: var(--surface); color: var(--fg); cursor: pointer; }}
#motion-toggle:hover {{ border-color: var(--muted); }}
:focus-visible {{ outline: 3px solid var(--p1); outline-offset: 2px; }}

/* Hoạt họa: chỉ chạy khi data-motion="on" (mặc định tắt nếu máy đặt giảm chuyển động). Trạng thái nghỉ = khung hình cuối. */
[data-motion="on"] .spin {{ animation: place 12s ease-in-out -8s infinite; }}
[data-motion="on"] .after {{ animation: after 12s linear -8s infinite; }}
[data-motion="on"] .try1 {{ animation: try1 12s linear -8s infinite; }}
[data-motion="on"] .drop {{ animation: drop 12s ease-out -8s infinite; }}
[data-motion="on"] .b0mark {{ animation: b0mark 12s linear -8s infinite; }}
[data-motion="on"] .lost {{ animation: lose 9s ease-in-out -6s infinite; }}
[data-motion="on"] .verdict, [data-motion="on"] .clutter {{ animation: verdict 9s linear -6s infinite; }}
[data-motion="on"] .box.dead {{ animation: dead 9s linear -6s infinite; }}
[data-motion="on"] .beam:not(.weak) {{ animation: fire 7s ease-out calc(var(--i) * .22s - 5s) infinite; }}
[data-motion="on"] .hit {{ animation: hit 7s linear calc(var(--i) * .22s - 5s) infinite; }}
@keyframes place {{ 0%, 8% {{ transform: rotate(0deg); }} 26%, 38% {{ transform: rotate({TRY1}deg); }} 54%, 100% {{ transform: rotate({FINAL:.2f}deg); }} }}
@keyframes after {{ 0%, 55% {{ opacity: 0; }} 62%, 100% {{ opacity: 1; }} }}
@keyframes try1 {{ 0%, 27% {{ opacity: 0; }} 31%, 100% {{ opacity: 1; }} }}
@keyframes drop {{ 0%, 8% {{ opacity: 0; scale: .5; }} 16%, 100% {{ opacity: 1; scale: 1; }} }}
@keyframes b0mark {{ 0%, 17% {{ opacity: 0; }} 22%, 100% {{ opacity: 1; }} }}
@keyframes lose {{ 0%, 22% {{ opacity: 1; }} 44%, 100% {{ opacity: .1; }} }}
@keyframes verdict {{ 0%, 42% {{ opacity: 0; }} 50%, 100% {{ opacity: 1; }} }}
@keyframes dead {{ 0%, 42% {{ stroke-dasharray: 100 0; }} 50%, 100% {{ stroke-dasharray: 3 3; }} }}
@keyframes fire {{ 0% {{ stroke-dashoffset: 1; }} 14%, 100% {{ stroke-dashoffset: 0; }} }}
@keyframes hit {{ 0%, 12% {{ opacity: 0; }} 16%, 100% {{ opacity: 1; }} }}
/* cột lớn dần khi cuộn tới: trang trí, trình duyệt không hỗ trợ thì cột đứng yên */
@supports ((animation-timeline: view()) and (animation-range: entry)) {{
  @keyframes grow {{ from {{ transform: scaleX(0); }} }}
  [data-motion="on"] .track i {{ animation: grow auto linear backwards; animation-timeline: view(); animation-range: entry 10% cover 28%; }}
}}
</style>

<div class="wrap">
<header>
  <p class="eyebrow">Bài tập lớn Cohort 5A · nhóm Labelking · cập nhật 01/12/2026</p>
  <h1>Chèn vật thể và thời tiết vào point cloud: đã làm gì, làm gì tiếp</h1>
  <div class="prose">
    <p>Bộ công cụ đã chạy trọn trên 404 keyframe nuScenes v1.0-mini (14.129 hộp, có bản đồ đường) và 24 frame VinFast. Cách chèn mới cho <strong>404/404 scene hợp lệ</strong>, so với 9/404 của cách dán thông thường, ở tốc độ khoảng 35.000–41.000 scene mỗi giờ máy. Mô hình mưa đã được khớp với 56 scene mưa thật.</p>
    <p class="muted">Hai việc còn thiếu trước khi báo số cuối: chưa có người duyệt, và định nghĩa "hợp lệ" của đề cần chốt lại vì chính dữ liệu thật cũng không đạt.</p>
  </div>
</header>

<section aria-labelledby="h-rail">
  <h2 id="h-rail">Đường đi của dự án</h2>
  <ol class="rail">
    <li><div><h3>Tìm hiểu thị trường</h3><p>Chưa có công cụ dùng ngay cho đúng bài toán. Có các mảnh rời: GT-sampling, Real3D-Aug, benchmark thời tiết, simulator.</p></div></li>
    <li><div><h3>Tool chính: chèn vật kèm cuboid</h3><p><code>insert.py</code>, hai chế độ B0 (baseline) và P1 (pilot), ghi nguồn gốc từng vật vào <code>manifest.jsonl</code>.</p></div></li>
    <li><div><h3>Checker scene hợp lệ và bộ sinh bẫy</h3><p><code>validate.py</code>: 5 mã lỗi chặn, 3 mã cảnh báo. Bắt 235/236 lỗi cố ý chèn vào.</p></div></li>
    <li><div><h3>Mưa và sương</h3><p><code>weather.py</code>: suy giảm theo khoảng cách, tự bỏ nhãn còn 0 điểm, kèm kiểu bỏ điểm đều để so sánh.</p></div></li>
    <li><div><h3>Năm tool phụ</h3><p>Stress test nhãn sống sót, cân bằng lớp, xuất task CVAT 3D, trang duyệt mù có bấm giờ, bảng so sánh.</p></div></li>
    <li><div><h3>Chạy trên nuScenes</h3><p>Bộ đọc không cần devkit; số điểm trong hộp khớp nuScenes với tương quan 0,9998.</p></div></li>
    <li><div><h3>Nối bản đồ đường của nuScenes</h3><p>Vùng lái được và hướng làn lấy từ map expansion; 96% điểm LiDAR mang nhãn mặt đường rơi đúng vào vùng lái được của bản đồ.</p></div></li>
    <li class="last-done"><div><h3>Hiệu chỉnh mưa bằng mưa thật</h3><p>So 56 scene mưa với 29 scene khô ở Boston. Mưa chủ yếu làm mặt đường tối đi và mất điểm, vật thể gần như không đổi.</p></div></li>
    <li class="gap"><p class="split">Cần làm tiếp</p></li>
    <li class="todo"><div><h3>Hai người duyệt 30 scene</h3><p>Để có tỉ lệ hợp lệ do người xác nhận và số scene hợp lệ trên giờ công.</p></div></li>
    <li class="todo"><div><h3>Chốt định nghĩa với mentor</h3><p>11% nhãn thật chồng nhau; 37% ô tô thật chờm qua mép vùng lái được.</p></div></li>
    <li class="todo"><div><h3>Kiểm chứng mô hình mưa trên ngày mưa khác</h3><p>Tham số mới khớp trên một ngày mưa ở Boston; còn 16 scene mưa ở Singapore chưa dùng.</p></div></li>
    <li class="todo"><div><h3>Đưa vật chèn ra xa hơn</h3><p>Bản đồ đã cho phép, nhưng 95% vật chèn vẫn nằm trong 30 mét.</p></div></li>
  </ol>
</section>

<section aria-labelledby="h-insert">
  <h2 id="h-insert">Tool chèn vật hoạt động thế nào</h2>
  <figure>
    <div class="pair">
      <div><p class="tag"><i class="b0"></i>B0 · dán ở đúng toạ độ cũ</p>{fig_b0}</div>
      <div><p class="tag"><i class="p1"></i>P1 · xoay quanh cảm biến</p>{fig_p1}</div>
    </div>
    <figcaption>Cùng một vật nguồn, cùng một scene đích, nhìn từ trên xuống. B0 đặt vật ở toạ độ nó từng có trong scene gốc, nơi mà ở scene mới là một toà nhà. P1 xoay vật quanh cảm biến nên khoảng cách và mặt có điểm vẫn đúng, bỏ góc rơi vào toà nhà, dừng ở góc nằm trọn trên mặt đường rồi xoá các điểm nằm trong bóng của vật.</figcaption>
  </figure>
  <div class="prose">
    <h3>Tỉ lệ scene hợp lệ, 3 vật chèn mỗi scene</h3>
  </div>
  <div class="legend"><span><i class="b0"></i>B0 baseline</span><span><i class="p1"></i>P1 pilot</span></div>
  <div class="bars">{valid}</div>
  <div class="note">
    <p><strong>P1 đạt 100% chưa phải bằng chứng độc lập</strong>, vì P1 được thiết kế để qua đúng các tiêu chí mà checker kiểm. Phép đo dưới đây không dùng ngưỡng nào của checker: chỉ hỏi bản đồ xem tâm của xe có nằm trong vùng lái được không.</p>
  </div>
  <div class="prose"><h3>Xe có tâm nằm ngoài vùng lái được của bản đồ</h3></div>
  <div class="legend"><span><i class="real"></i>Nhãn thật</span><span><i class="b0"></i>B0 baseline</span><span><i class="p1"></i>P1 pilot</span></div>
  <div class="bars">{offroad}</div>
  <div class="prose"><p>B0 đặt xe ra ngoài đường nhiều gấp 5 lần dữ liệu thật. Ngoài ra checker bắt 234/236 lỗi cố ý chèn vào và báo nhầm 0/973 vật sạch. Con số do người xác nhận vẫn chưa có.</p></div>
  <div class="prose">
    <h3>Ưu tiên lớp hiếm khi chọn vật nguồn</h3>
    <p>Chênh lệch giữa lớp nhiều nhất và ít nhất giảm từ 95 lần xuống 43 lần (car có 5.516 nhãn, không vẽ ở đây).</p>
  </div>
  <div class="legend"><span><i class="real"></i>Nhãn thật</span><span><i class="p1"></i>Sau khi chèn</span></div>
  <div class="bars">{balance}</div>
</section>

<section aria-labelledby="h-road">
  <h2 id="h-road">Bản đồ đường cho phép đặt vật ở xa</h2>
  <figure>
    <div class="scroll">{fig_beam}</div>
    <figcaption>Nhìn ngang, chiều cao được phóng to. LiDAR 32 tia của nuScenes chạm mặt đường lần cuối ở khoảng 32 mét, nên nếu chỉ dựa vào tia thì ngoài 25 mét gần như không xác nhận được chỗ nào là đường. Bản đồ trả lời câu đó mà không cần tia chạm tới. Ở xa đường cong hoặc rẽ nên điểm thẳng phía trước xe không còn là đường, vì thế đường xanh cũng giảm dần.</figcaption>
  </figure>
  <div class="legend"><span><i class="real"></i>Chỉ tia LiDAR</span><span><i class="p1"></i>Dùng bản đồ</span></div>
  <div class="prose">
    <p>Vật do P1 chèn giờ xa nhất 60 mét (trước là 29 mét), nhưng trung vị vẫn là 14 mét và chỉ 5% nằm ngoài 30 mét. Lý do: vật nguồn giữ nguyên khoảng cách gốc, và ở xa độ cao mặt đất ước lượng kém nên nhiều lần thử bị loại.</p>
    <p>Bản đồ cũng cho kiểm hướng làn. Trong dữ liệu thật chỉ 3 xe bị coi là ngược chiều; B0 chèn 28 xe ngược chiều; P1 loại 192 lần thử như vậy.</p>
  </div>
</section>

<section aria-labelledby="h-weather">
  <h2 id="h-weather">Thời tiết: bỏ điểm đều không giống sương, cũng không giống mưa</h2>
  <figure>
    <div class="pair">
      <div><p class="tag"><i class="b0"></i>Bỏ ngẫu nhiên đều 50% (cách đề mô tả)</p>{strip("naive")}</div>
      <div><p class="tag"><i class="p1"></i>Sương, tầm nhìn 50 m</p>{strip("fog")}</div>
    </div>
    <figcaption>Minh hoạ với ba vật ở 8, 25 và 50 mét; cảm biến ở bên trái. Bỏ đều lấy mất một nửa số điểm ở mọi khoảng cách. Sương chỉ bỏ 7% số điểm nhưng dồn hết vào phía xa, và thêm điểm tán xạ gần cảm biến. Nhãn còn 0 điểm bị bỏ và ghi lại.</figcaption>
  </figure>
  <div class="prose"><h3>Phần trăm nhãn nuScenes còn từ 5 điểm trở lên (8.418 nhãn)</h3></div>
  <div class="tablewrap"><table>
    <thead><tr><th>Điều kiện</th><th>0–10 m</th><th>20–30 m</th><th>30–40 m</th><th>40–60 m</th></tr></thead>
    <tbody>
      <tr><td>Bỏ đều 50%</td><td>94%</td><td>64%</td><td>46%</td><td>38%</td></tr>
      <tr><td>Sương 100 m</td><td>100%</td><td>100%</td><td>96%</td><td>77%</td></tr>
      <tr><td>Sương 50 m</td><td>100%</td><td>90%</td><td>32%</td><td class="zero">0%</td></tr>
      <tr><td>Mưa đã hiệu chỉnh, 25 mm/h</td><td>100%</td><td>97%</td><td>95%</td><td>97%</td></tr>
      <tr><td>Mưa 25 mm/h, hệ số Goodin</td><td>100%</td><td>77%</td><td>12%</td><td class="zero">0%</td></tr>
    </tbody>
  </table></div>
  <div class="prose">
    <h3>Mưa thật trong nuScenes: mặt đường mất điểm, vật thể thì không</h3>
    <p>So 56 scene mưa với 29 scene khô cùng ở Boston. Trong mưa, LiDAR mất 11% số tia phản hồi; mặt đường tối đi 87%; điểm trên vật thể ở 15–20 mét còn 98%.</p>
  </div>
  <figure>
    <div class="scroll">{fig_rain}</div>
    <figcaption>Mưa thật làm mất nhiều điểm mặt đất nhất ở 25–30 mét, nơi tia quét sượt qua mặt đường ướt. Mô hình đường ướt sau khi hiệu chỉnh bám theo đường đó. Bỏ đều 30% thì phẳng, vì nó không phân biệt mặt đường với vật thể hay gần với xa.</figcaption>
  </figure>
  <div class="legend"><span><i class="b0"></i>Mưa thật</span><span><i class="p1"></i>Mưa mô phỏng đã hiệu chỉnh</span><span><i class="real"></i>Bỏ đều 30%</span></div>
  <div class="note">
    <p><strong>Mô hình mưa mới được khớp, chưa được kiểm chứng.</strong> Bốn tham số được khớp trên chính 85 scene này, và mọi scene mưa trong đó thu cùng một ngày. Hệ số tắt dần kiểu Goodin trong tài liệu thì quá mạnh: nó xoá sạch nhãn ngoài 40 mét, trong khi mưa thật gần như không đụng tới vật thể.</p>
  </div>
</section>

<section aria-labelledby="h-next">
  <h2 id="h-next">Việc cần làm tiếp</h2>
  <ol class="next">
    <li><h3>Hai người duyệt 30 scene trong <code>out_nusc/review/</code></h3>
      <dl><dt>Vì sao</dt><dd>Đề chấm tỉ lệ scene hợp lệ và số scene mỗi giờ. Cả hai hiện mới là số của máy.</dd>
      <dt>Cách làm</dt><dd>Chạy <code>python3 -m http.server --directory out_nusc/review</code>, mở trang, duyệt, tải CSV, rồi <code>tools.py score</code>. Trong 30 scene có scene bẫy để đo độ tỉnh của người duyệt.</dd>
      <dt>Kết quả</dt><dd>Tỉ lệ hợp lệ do người xác nhận, giờ công, và tỉ lệ người với checker đồng ý nhau.</dd></dl></li>
    <li><h3>Chốt hai định nghĩa với mentor</h3>
      <dl><dt>Không chồng</dt><dd>11% nhãn thật của nuScenes đã giao nhau: trailer 71%, rào chắn 33%, người đi bộ 14%, ô tô 0%. Cần quyết định có miễn cho rơ-moóc, rào chắn và nhóm người không.</dd>
      <dt>Đúng mặt đường</dt><dd>94% ô tô thật có tâm trên vùng lái được, nhưng chỉ 63% có cả đáy hộp nằm trọn trong đó vì xe đỗ sát lề chờm qua mép. Cần chọn: tính theo tâm, theo cả đáy hộp, hay cho nới mép (nới 0,5 m thì 84% đạt).</dd>
      <dt>Hệ quả</dt><dd>Theo cách hiểu chặt nhất đang dùng, một scene thật gần như không bao giờ hợp lệ. So sánh nên làm theo từng vật và so với mốc dữ liệu thật.</dd></dl></li>
    <li><h3>Kiểm chứng mô hình mưa trên ngày mưa khác</h3>
      <dl><dt>Vì sao</dt><dd>Tham số đường ướt được khớp trên một ngày mưa ở Boston. Chưa biết nó có đúng với cơn mưa khác, mặt đường khác không.</dd>
      <dt>Dữ liệu</dt><dd>16 scene mưa ở Singapore nằm trong gói keyframe số 10 (6,2 GB trên kho mở AWS, không cần đăng nhập).</dd>
      <dt>Cách làm</dt><dd>Chạy lại <code>calib_rain.py</code> trên gói đó mà không sửa tham số, rồi xem sai lệch có còn nhỏ không.</dd></dl></li>
    <li><h3>Đưa vật chèn ra xa hơn</h3>
      <dl><dt>Vì sao</dt><dd>Lớp hiếm và vật ở xa là hai chỗ dữ liệu thật thiếu nhất; hiện mới giải quyết được lớp hiếm.</dd>
      <dt>Hướng làm</dt><dd>Chọn vật nguồn theo khoảng cách thay vì ngẫu nhiên, và cải thiện ước lượng độ cao mặt đất ở xa.</dd></dl></li>
  </ol>
  <div class="prose"><p class="muted">Mã nguồn và số liệu đầy đủ nằm trong thư mục <code>source-tool/lidar-scene-studio</code>; chạy lại mọi con số bằng <code>sh run_all.sh</code>.</p></div>
</section>
</div>

<button type="button" id="motion-toggle">Tạm dừng hoạt họa</button>
<script>
const root = document.documentElement;
const btn = document.getElementById("motion-toggle");
const reduce = matchMedia("(prefers-reduced-motion: reduce)");
function setMotion(on) {{
  root.dataset.motion = on ? "on" : "off";
  btn.textContent = on ? "Tạm dừng hoạt họa" : "Phát hoạt họa";
}}
setMotion(!reduce.matches);
reduce.addEventListener("change", (e) => setMotion(!e.matches));
btn.addEventListener("click", () => setMotion(root.dataset.motion !== "on"));
</script>
'''
OUT.write_text(HTML)
print(OUT, len(HTML))
