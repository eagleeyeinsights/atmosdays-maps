"""Surface-based CAPE with a grid of small hodographs on top, for the forecast models and the
mesoanalysis page (the idea is Pivotal Weather's "SBCAPE, Hodographs" map).

A hodograph draws the wind at each height as a point around the cross: farther from it is stronger,
and the side it is on is where the wind blows toward. Rings are 20 and 40 knots."""
import io

import numpy as np
from matplotlib.backends.backend_agg import FigureCanvasAgg
from matplotlib.collections import LineCollection
from matplotlib.figure import Figure
from matplotlib.patheffects import withStroke
from PIL import Image

KEY = "capehodo"
KT = 1.94384
SIZE = 2  # twice the size of the other maps, so the hodographs stay readable zoomed in
# 0-1, 1-3, 3-6 and 6-9 km, the colors on Pivotal and in most sounding programs
LAYERS = [("#d946ef", 0, 1000), ("#dc2626", 1000, 3000), ("#15803d", 3000, 6000), ("#ca8a04", 6000, 9000)]
# 0.25 degree GFS files have a level every 50 mb above 900 mb, the 3 km models one every 25.
LEVELS = {m: [1000, 975, 950, 925, 900, *(range(850, 200, -50) if m == "gfs" else range(875, 200, -25))] for m in ("gfs", "hrrr", "rrfs")}
# Model: (standard map pixels between hodographs, hours between maps). The 3 km models' level files
# are big, so they get one every 3 hours.
MODELS = {"gfs": (42, 6), "hrrr": (48, 3), "rrfs": (48, 3)}
NAME = "Storm fuel (SBCAPE) and hodographs"


def draw(size, fill, gap, spots):
    """`fill` is the shading (or None). `spots` are (x, y, heights above ground, u, v, marks) in
    standard map pixels, meters and knots (east and north); marks are (u, v, color) circles."""
    width, height = size
    fig = Figure(figsize=(width * SIZE / 100, height * SIZE / 100), dpi=100, facecolor="none")
    FigureCanvasAgg(fig)
    ax = fig.add_axes([0, 0, 1, 1])
    ax.set_axis_off()
    ax.set_xlim(0, width)
    ax.set_ylim(height, 0)
    if fill is not None:
        ax.imshow(fill, extent=(0, width, height, 0), interpolation="bilinear", alpha=0.75)
    scale = gap * 0.46 / 40  # the 40-knot rings of neighbors almost touch
    a = np.linspace(0, 2 * np.pi, 41)
    rings, crosses, parts, circles = [], [], [[] for _ in LAYERS], []
    for x, y, z, u, v, marks in spots:
        for (_, lo, hi), lines in zip(LAYERS, parts):
            h = np.linspace(lo, hi, 13)
            lines.append(np.c_[x + np.interp(h, z, u) * scale, y - np.interp(h, z, v) * scale])
        rings += [np.c_[x + r * scale * np.cos(a), y + r * scale * np.sin(a)] for r in (20, 40)]
        arm = 40 * scale
        crosses += [np.array([[x - arm, y], [x + arm, y]]), np.array([[x, y - arm], [x, y + arm]])]
        circles += [(x + mu * scale, y - mv * scale, color) for mu, mv, color in marks]
    if not rings:
        return b""
    ax.add_collection(LineCollection(rings, colors="#475569", linewidths=0.7, alpha=0.7))
    ax.add_collection(LineCollection(crosses, colors="#475569", linewidths=0.45, alpha=0.6))
    for (color, *_), lines in zip(LAYERS, parts):
        ax.add_collection(LineCollection(lines, colors=color, linewidths=2.2, capstyle="round",
                                         path_effects=[withStroke(linewidth=3.8, foreground="white", alpha=0.85)]))
    if circles:
        cx, cy, colors = zip(*circles)
        ax.scatter(cx, cy, s=15, facecolors="white", edgecolors=colors, linewidths=1.3, zorder=5)
    return webp(fig, 160)


def webp(fig, colors):
    fig.canvas.draw()
    return packed(Image.fromarray(np.asarray(fig.canvas.buffer_rgba()).copy()), colors)


def packed(pic, colors):
    """Thin lines on a clear background take half the space with a short list of colors."""
    out = io.BytesIO()
    pic.quantize(colors, method=Image.Quantize.FASTOCTREE).convert("RGBA").save(out, format="WEBP", lossless=True, method=4)
    return out.getvalue()


def register(rm):
    """Adds the map to the models that have it."""
    rm.FIELD_NAMES[KEY] = NAME
    rm.FIELD_GROUPS[KEY] = rm.FIELD_GROUPS["shear"]
    rm.FIELD_LEGEND[KEY] = "cape"
    rm.MAP_ORDER.insert(rm.MAP_ORDER.index("shear"), KEY)
    for m in MODELS:
        rm.MODELS[m]["maps"] = rm.ordered([*rm.MODELS[m]["maps"], KEY])


def wants(model, h):
    return model in MODELS and h % MODELS[model][1] == 0


def winds(rm, model, run, h):
    """Heights and winds at the hodograph levels, from the model's level file."""
    def is_level(var, p):
        return lambda v, lev, f, r: v == var and lev == f"{p} mb"
    want = {f"{n}{p}": is_level(var, p) for n, var in (("z", "HGT"), ("u", "UGRD"), ("v", "VGRD")) for p in LEVELS[model]}
    ground = {"zs": lambda v, lev, f, r: v == "HGT" and lev == "surface",
              "u10": lambda v, lev, f, r: v == "UGRD" and lev == "10 m above ground",
              "v10": lambda v, lev, f, r: v == "VGRD" and lev == "10 m above ground"}
    urls = {}
    for part, need in (("levels", want), ("ground", ground)):
        urls.setdefault(rm.snd_url(model, run, h, part), {}).update(need)
    out = {}
    for url, need in urls.items():
        spans = rm.idx_spans(rm.get(url + ".idx").decode(), need)
        raw = rm.ranges_get(url, spans)
        rm.unpack_parts(raw, spans)
        out.update({k: rm.decode(v) for k, v in raw.items()})
    missing = [k for k in (*want, *ground) if k not in out]
    if missing:
        raise RuntimeError(f"{model} +{h}h has no {missing[:4]}")
    return out


def model_map(rm, model, run, h, ar, cape):
    g = winds(rm, model, run, h)
    gap = MODELS[model][0]
    ys, xs = np.arange(gap // 2, ar.height - gap // 3, gap), np.arange(gap // 2, ar.width - gap // 3, gap)
    at = rm.Sampler({"south": 0, "west": 0, "step": 1, "ny": 1, "nx": 1})
    at.lats, at.lons = ar.lats[ys], ar.lons[xs]
    zs = at.sample(g["zs"])
    u10, v10 = at.wind(g["u10"], g["v10"])
    z = np.stack([at.sample(g[f"z{p}"]) for p in LEVELS[model]]) - zs
    uv = [at.wind(g[f"u{p}"], g[f"v{p}"]) for p in LEVELS[model]]
    u, v = np.stack([a for a, _ in uv]), np.stack([b for _, b in uv])
    spots = []
    for j, y in enumerate(ys):
        for i, x in enumerate(xs):
            up = z[:, j, i] > 30  # levels under the ground are made up
            cu, cv = np.r_[u10[j, i], u[up, j, i]], np.r_[v10[j, i], v[up, j, i]]
            if up.sum() > 4 and np.isfinite(cu).all() and np.isfinite(cv).all():
                spots.append((x + 0.5, y + 0.5, np.r_[10, z[up, j, i]], cu * KT, cv * KT, ()))
    return draw((ar.width, ar.height), None if cape is None else rm.colorize(cape, "cape"), gap, spots)
