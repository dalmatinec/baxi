"""🎄 Рисунок ёлки: фон и сама ёлка рисуются один раз и лежат в data/newyear/base.png, игрушки, гирлянды и звезда
накладываются поверх при каждом обновлении. Всё рисует код, картинки скачивать не нужно.
Места: 0 звезда, 1-5 гирлянды, 6-49 игрушки (44 штуки). Спонсорские игрушки занимают места игрушек."""

import io
import math
import random
from functools import lru_cache
from pathlib import Path

from bot import config

try:
    import numpy as np
    from PIL import Image, ImageDraw, ImageFilter
except ImportError:   # без Pillow ёлка не рисуется, бот работает дальше
    Image = None

W, H, S = 1080, 1350, 2           # S: рисуем вдвое крупнее и уменьшаем, края гладкие
CX, TOP, BOT, HALF = 540, 170, 1040, 430
STAR, GARLANDS, FIRST_TOY, SLOTS = 0, 5, 6, 50
DIR = config.DATA_DIR / "newyear"
BASE = DIR / "base.png"
BALLS = [(214, 30, 60), (40, 110, 230), (240, 180, 40), (150, 70, 220), (230, 235, 245), (30, 180, 140)]
BULBS = [(255, 214, 102), (255, 90, 120), (110, 200, 255), (130, 255, 170)]


def half_at(y: float) -> float:
    t = (y - TOP) / (BOT - TOP)
    return HALF * max(t, 0) ** 0.95 * (0.9 + 0.1 * math.sin(t * 40))


def _grad(w, h, stops):
    ys = np.linspace(0, 1, h)
    out = np.zeros((h, 3))
    for (p0, c0), (p1, c1) in zip(stops, stops[1:], strict=False):
        m = (ys >= p0) & (ys <= p1)
        t = ((ys[m] - p0) / (p1 - p0))[:, None]
        out[m] = np.array(c0) * (1 - t) + np.array(c1) * t
    return Image.fromarray(np.repeat(out[:, None, :], w, axis=1).astype("uint8"), "RGB")


def _background(r: random.Random):
    img = _grad(W, H, [(0, (6, 10, 34)), (0.55, (24, 26, 72)), (1, (46, 34, 86))]).convert("RGBA")
    lay = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    d = ImageDraw.Draw(lay)
    for _ in range(26):   # огни домов вдали
        x, y, rr = r.randint(0, W), r.randint(820, 1080), r.randint(10, 34)
        c = r.choice([(255, 196, 110), (255, 160, 90), (255, 220, 150), (140, 180, 255)])
        d.ellipse((x - rr, y - rr, x + rr, y + rr), fill=c + (r.randint(60, 140),))
    img.alpha_composite(lay.filter(ImageFilter.GaussianBlur(9)))
    st = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    sd = ImageDraw.Draw(st)
    for _ in range(220):
        sd.point((r.randint(0, W), r.randint(0, 700)), fill=(255, 255, 255, r.randint(50, 230)))
    img.alpha_composite(st)
    g = Image.new("RGBA", (W * S, H * S), (0, 0, 0, 0))
    gd = ImageDraw.Draw(g)
    gd.ellipse((-500 * S, 1040 * S, 800 * S, 1760 * S), fill=(206, 220, 244, 255))
    gd.ellipse((300 * S, 1070 * S, 1600 * S, 1800 * S), fill=(226, 236, 252, 255))
    sh = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    ImageDraw.Draw(sh).ellipse((CX - 420, 1035, CX + 420, 1105), fill=(30, 40, 90, 110))
    img.alpha_composite(g.resize((W, H), Image.LANCZOS))
    img.alpha_composite(sh.filter(ImageFilter.GaussianBlur(18)))
    return img


def _tree(r: random.Random):
    big = Image.new("RGBA", (W * S, H * S), (0, 0, 0, 0))
    d = ImageDraw.Draw(big)
    d.polygon([((CX - 34) * S, 960 * S), ((CX + 34) * S, 960 * S), ((CX + 44) * S, 1070 * S),
               ((CX - 44) * S, 1070 * S)], fill=(78, 48, 30))
    cone = [(CX * S, (TOP - 10) * S)]
    cone += [((CX + half_at(TOP + (BOT - TOP) * k / 40) * 0.86) * S, (TOP + (BOT - TOP) * k / 40) * S) for k in range(41)]
    cone += [((CX - half_at(TOP + (BOT - TOP) * k / 40) * 0.86) * S, (TOP + (BOT - TOP) * k / 40) * S)
             for k in range(40, -1, -1)]
    d.polygon(cone, fill=(10, 42, 26))
    branches = []
    for layer in range(5):   # сзади вперёд: от тёмного к светлому
        depth = layer / 4
        for _ in range(150):
            y = TOP + 4 + (BOT - TOP - 40) * (r.random() ** 0.85)
            side = r.choice((-1, 1))
            branches.append((depth, y, side, half_at(y) * (0.55 + 0.45 * r.random()) * (0.75 + 0.25 * depth)))
    branches.sort(key=lambda b: (b[0], b[1]))
    for depth, y, side, reach in branches:
        n = int(18 + reach / 6)
        x0 = CX + side * r.uniform(-25, 20)
        droop = r.uniform(0.18, 0.38)
        for i in range(n):   # ветка: хребет с иголками
            t = i / n
            px, py = x0 + side * reach * t, y + reach * droop * t * t
            light = min(1.15, 0.35 + 0.55 * depth + 0.25 * t - 0.25 * max(0, side) * t)   # свет слева сверху
            base = (int(8 + 34 * light), int(40 + 78 * light), int(24 + 36 * light))
            for j in (-1, 1):
                ln = (10 + 14 * (1 - abs(t - 0.5) * 2)) * (0.8 + 0.4 * r.random())
                ang = math.atan2(reach * droop * 2 * t, side * reach) + j * (0.9 + 0.2 * r.random())
                ex, ey = px + math.cos(ang) * ln * side * (1 if side > 0 else -1), py + math.sin(ang) * ln + 4
                d.line((px * S, py * S, ex * S, ey * S), fill=base, width=int(2.6 * S))
            if depth > 0.7 and t > 0.55 and r.random() < 0.12 and y < 1000:   # снег на кончиках
                rr = r.uniform(3, 7)
                d.ellipse(((px - rr) * S, (py - rr - 4) * S, (px + rr) * S, (py + rr * 0.4 - 4) * S),
                          fill=(236, 244, 255, 230))
    img = big.resize((W, H), Image.LANCZOS)
    shade = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    ImageDraw.Draw(shade).polygon([(CX + 10, TOP + 80), (CX + HALF + 40, BOT), (CX + 40, BOT)], fill=(0, 10, 20, 70))
    clip = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    clip.paste(shade.filter(ImageFilter.GaussianBlur(40)), (0, 0), img.split()[3])
    img.alpha_composite(clip)
    return img


@lru_cache(maxsize=1)
def base():
    """Фон с ёлкой без игрушек: рисуется один раз (пара секунд) и хранится в файле."""
    if BASE.exists():
        return Image.open(BASE).convert("RGBA")
    r = random.Random(42)
    img = _background(r)
    img.alpha_composite(_tree(r))
    DIR.mkdir(parents=True, exist_ok=True)
    img.save(BASE)
    return img


@lru_cache(maxsize=1)
def toy_slots() -> list[tuple[float, float]]:
    """44 места для игрушек по всей ёлке, не теснее 62 px друг к другу."""
    r = random.Random(7)
    out, tries = [], 0
    while len(out) < SLOTS - FIRST_TOY and tries < 50000:
        tries += 1
        y = TOP + 110 + (BOT - 80 - TOP - 110) * math.sqrt(r.random())
        hw = half_at(y) * 0.8
        x = r.uniform(CX - hw, CX + hw)
        if all((x - a) ** 2 + (y - b) ** 2 > 62 ** 2 for a, b in out):
            out.append((x, y))
    return out


def garland(i: int) -> list[tuple[float, float]]:
    y0 = TOP + 160 + i * 150
    pts = []
    for k in range(22):
        t = k / 21
        y = y0 + 90 * t + 18 * math.sin(t * math.pi)
        hw = half_at(y) * 0.88
        pts.append((CX - hw + 2 * hw * t, y))
    return pts


# ---------- игрушки: рисуем на маленьком квадрате и кладём на место ----------

def _tile(size: int = 70):
    return Image.new("RGBA", (size * S, size * S), (0, 0, 0, 0))


def _put(img, tile, x: float, y: float) -> None:
    t = tile.resize((tile.width // S, tile.height // S), Image.LANCZOS)
    img.alpha_composite(t, (int(x - t.width / 2), int(y - t.height / 2)))


def _ball(c, r: int = 19):
    t = _tile()
    d = ImageDraw.Draw(t)
    X = Y = 35 * S
    RR = r * S
    d.rectangle((X - 5 * S, Y - RR - 7 * S, X + 5 * S, Y - RR + 3 * S), fill=(214, 184, 96))
    for k in range(14, 0, -1):
        f = k / 14
        col = tuple(min(255, int(cc * (0.45 + 0.75 * (1 - f)) + 40 * (1 - f) ** 2)) for cc in c)
        rr, o = RR * f, -RR * 0.25 * (1 - f)
        d.ellipse((X - rr + o, Y - rr + o, X + rr + o, Y + rr + o), fill=col)
    d.ellipse((X - RR * 0.55, Y - RR * 0.62, X - RR * 0.15, Y - RR * 0.25), fill=(255, 255, 255, 210))
    return t


def _bell():
    t = _tile()
    d = ImageDraw.Draw(t)
    X, Y, k = 35 * S, 35 * S, S
    d.polygon([(X - 6 * k, Y - 20 * k), (X + 6 * k, Y - 20 * k), (X + 14 * k, Y + 6 * k), (X + 20 * k, Y + 12 * k),
               (X - 20 * k, Y + 12 * k), (X - 14 * k, Y + 6 * k)], fill=(232, 178, 50))
    d.polygon([(X - 6 * k, Y - 20 * k), (X - 1 * k, Y - 20 * k), (X - 6 * k, Y + 10 * k), (X - 16 * k, Y + 10 * k)],
              fill=(255, 226, 130))
    d.ellipse((X - 5 * k, Y + 9 * k, X + 5 * k, Y + 19 * k), fill=(170, 120, 30))
    d.polygon([(X - 12 * k, Y - 24 * k), (X, Y - 18 * k), (X + 12 * k, Y - 24 * k), (X, Y - 14 * k)], fill=(200, 30, 50))
    return t


def _candy():
    t = _tile()
    d = ImageDraw.Draw(t)
    X, Y, k = 35 * S, 35 * S, S
    d.line((X, Y + 22 * k, X, Y - 8 * k), fill=(250, 250, 250), width=9 * k)
    d.arc((X - 12 * k, Y - 22 * k, X + 2 * k, Y - 2 * k), 180, 360, fill=(250, 250, 250), width=9 * k)
    for i in range(5):
        yy = Y + 18 * k - i * 8 * k
        d.line((X - 4 * k, yy + 3 * k, X + 4 * k, yy - 3 * k), fill=(220, 30, 50), width=4 * k)
    d.line((X - 10 * k, Y - 12 * k, X - 4 * k, Y - 20 * k), fill=(220, 30, 50), width=4 * k)
    return t


def _flake(r: int = 20):
    t = _tile()
    d = ImageDraw.Draw(t)
    X = Y = 35 * S
    for a in range(6):
        ang = a * math.pi / 3
        d.line((X, Y, X + r * S * math.cos(ang), Y + r * S * math.sin(ang)), fill=(240, 248, 255), width=4 * S)
        for b in (-1, 1):
            mx, my = X + 0.6 * r * S * math.cos(ang), Y + 0.6 * r * S * math.sin(ang)
            d.line((mx, my, mx + 7 * S * math.cos(ang + b * 0.8), my + 7 * S * math.sin(ang + b * 0.8)),
                   fill=(240, 248, 255), width=3 * S)
    return t


def _bow():
    t = _tile()
    d = ImageDraw.Draw(t)
    X, Y, k = 35 * S, 35 * S, S
    d.polygon([(X, Y), (X - 22 * k, Y - 13 * k), (X - 22 * k, Y + 13 * k)], fill=(214, 36, 70))
    d.polygon([(X, Y), (X + 22 * k, Y - 13 * k), (X + 22 * k, Y + 13 * k)], fill=(214, 36, 70))
    d.polygon([(X - 3 * k, Y + 2 * k), (X - 12 * k, Y + 24 * k), (X - 5 * k, Y + 22 * k)], fill=(180, 20, 50))
    d.polygon([(X + 3 * k, Y + 2 * k), (X + 12 * k, Y + 24 * k), (X + 5 * k, Y + 22 * k)], fill=(180, 20, 50))
    d.ellipse((X - 6 * k, Y - 6 * k, X + 6 * k, Y + 6 * k), fill=(240, 70, 100))
    return t


@lru_cache(maxsize=64)
def _sponsor(path: str):
    """Игрушка спонсора: картинка в круге с золотым ободком, петелькой и бликом. Подойдёт любая картинка,
    лучше квадратная, от 256 px; логотип на прозрачном фоне ляжет на белый блестящий шар."""
    size, r = 80, 30
    t = _tile(size)
    d = ImageDraw.Draw(t)
    X = Y = size // 2 * S
    RR = r * S
    d.rectangle((X - 6 * S, Y - RR - 9 * S, X + 6 * S, Y - RR + 3 * S), fill=(214, 184, 96))
    d.ellipse((X - RR - 4 * S, Y - RR - 4 * S, X + RR + 4 * S, Y + RR + 4 * S), fill=(214, 170, 60))
    pic = Image.open(path).convert("RGBA")
    side = min(pic.size)
    pic = pic.crop(((pic.width - side) // 2, (pic.height - side) // 2, (pic.width + side) // 2,
                    (pic.height + side) // 2)).resize((RR * 2, RR * 2), Image.LANCZOS)
    under = Image.new("RGBA", pic.size, (245, 245, 250, 255))
    under.alpha_composite(pic)
    mask = Image.new("L", pic.size, 0)
    ImageDraw.Draw(mask).ellipse((0, 0, RR * 2, RR * 2), fill=255)
    t.paste(under, (X - RR, Y - RR), mask)
    gloss = Image.new("RGBA", t.size, (0, 0, 0, 0))
    ImageDraw.Draw(gloss).ellipse((X - RR * 0.6, Y - RR * 0.75, X - RR * 0.05, Y - RR * 0.3), fill=(255, 255, 255, 120))
    t.alpha_composite(gloss)
    return t


@lru_cache(maxsize=16)
def toy_tile(kind: str, color: int = 0):
    return {"ball": lambda: _ball(BALLS[color % len(BALLS)]), "flake": _flake, "candy": _candy,
            "bell": _bell, "bow": _bow}[kind]()


def _star(img, lit: bool) -> None:
    cx, cy, r = CX, TOP - 6, 58
    if lit:
        g = Image.new("RGBA", (W, H), (0, 0, 0, 0))
        ImageDraw.Draw(g).ellipse((cx - 150, cy - 150, cx + 150, cy + 150), fill=(255, 220, 120, 140))
        img.alpha_composite(g.filter(ImageFilter.GaussianBlur(40)))
    t = _tile(140)
    d = ImageDraw.Draw(t)

    def pts(rr):
        return [((70 + (rr if k % 2 == 0 else rr * 0.45) * math.cos(-math.pi / 2 + k * math.pi / 5)) * S,
                 (70 + (rr if k % 2 == 0 else rr * 0.45) * math.sin(-math.pi / 2 + k * math.pi / 5)) * S)
                for k in range(10)]
    d.polygon(pts(r), fill=(240, 180, 40))
    d.polygon(pts(r * 0.7), fill=(255, 214, 90))
    d.polygon(pts(r * 0.35), fill=(255, 245, 200))
    _put(img, t, cx, cy)


def _snow(img) -> None:
    s = Image.new("RGBA", img.size, (0, 0, 0, 0))
    d = ImageDraw.Draw(s)
    r = random.Random(9)
    for _ in range(150):
        x, y, rr = r.randint(0, W), r.randint(0, H), r.choice((1.5, 2, 2, 3, 4))
        d.ellipse((x - rr, y - rr, x + rr, y + rr), fill=(255, 255, 255, r.randint(90, 220)))
    img.alpha_composite(s)


def render(toys: list[dict], lit: bool, size: int = 1080) -> bytes | None:
    """toys: [{'slot': номер места, 'kind': ball/flake/candy/bow/bell/garland/star/sponsor, 'color': 0-5,
    'file': путь к картинке спонсора}]. Возвращает JPEG."""
    if Image is None:
        return None
    img = base().copy()
    by_slot = {t["slot"]: t for t in toys}
    wire = Image.new("RGBA", (W * S, H * S), (0, 0, 0, 0))
    wd = ImageDraw.Draw(wire)
    glow = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    gd = ImageDraw.Draw(glow)
    for gi in range(GARLANDS):
        if gi + 1 not in by_slot:
            continue
        pts = garland(gi)
        wd.line([(x * S, y * S) for x, y in pts], fill=(30, 26, 18), width=2 * S)
        for k, (x, y) in enumerate(pts):
            c = BULBS[(k + gi) % len(BULBS)]
            wd.ellipse(((x - 6) * S, (y - 7) * S, (x + 6) * S, (y + 7) * S), fill=c if lit else tuple(int(v * 0.45) for v in c))
            if lit:
                gd.ellipse((x - 20, y - 20, x + 20, y + 20), fill=c + (170,))
    if lit:
        img.alpha_composite(glow.filter(ImageFilter.GaussianBlur(10)))
        warm = Image.new("RGBA", (W, H), (0, 0, 0, 0))
        ImageDraw.Draw(warm).ellipse((CX - 560, 150, CX + 560, 1150), fill=(255, 180, 80, 46))
        img.alpha_composite(warm.filter(ImageFilter.GaussianBlur(100)))
    img.alpha_composite(wire.resize((W, H), Image.LANCZOS))
    spots = toy_slots()
    for slot, t in sorted(by_slot.items()):
        if slot < FIRST_TOY or slot - FIRST_TOY >= len(spots):
            continue
        x, y = spots[slot - FIRST_TOY]
        try:
            tile = _sponsor(t["file"]) if t["kind"] == "sponsor" else toy_tile(t["kind"], t.get("color", 0))
        except Exception:
            continue   # картинку спонсора удалили или она битая: место просто пустое
        _put(img, tile, x, y)
    if STAR in by_slot:
        _star(img, lit)
    _snow(img)
    out = img.convert("RGB")
    if size != W:
        out = out.resize((size, round(H * size / W)), Image.LANCZOS)
    buf = io.BytesIO()
    out.save(buf, "JPEG", quality=90)
    return buf.getvalue()


def sponsor_path(name: str) -> Path:
    return DIR / "sponsors" / name
