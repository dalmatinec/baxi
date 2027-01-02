"""Гифка прокрута для чата: колесо делает несколько оборотов, плавно тормозит на секторе, сектор подсвечивается.
Рисуется Pillow один раз на сектор (кэш в data/wheel, file_id Telegram в kv), дальше уходит мгновенно."""

import hashlib
import io
import json
import math
from pathlib import Path

from bot import config

SIZE = 360            # сторона гифки
FPS = 20
SPIN_SEC, HOLD_SEC = 3.6, 1.6
TURNS = 4
DIR = Path(config.DATA_DIR) / "wheel"


def signature(sectors: list[dict]) -> str:
    """Меняются сектора: меняются и гифки."""
    raw = json.dumps([(s["label"], s.get("emoji", "")) for s in sectors], ensure_ascii=False)
    return hashlib.md5(raw.encode()).hexdigest()[:10]


def _font(size: int):
    from PIL import ImageFont
    from bot.economy.cards import ASSETS
    return ImageFont.truetype(str(ASSETS / "font-bold.otf"), size)


def _hex(c: str) -> tuple[int, int, int]:
    c = c.lstrip("#")
    return tuple(int(c[i:i + 2], 16) for i in (0, 2, 4))


def _disc(sectors: list[dict], colors: list[str], win: int | None = None):
    """Диск колеса без указателя, сектор 0 сверху, по часовой стрелке."""
    from PIL import Image, ImageDraw
    S = SIZE * 2   # рисуем вдвое крупнее, потом уменьшаем: ровные края
    r = S // 2 - 30
    img = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    n = len(sectors)
    step = 360 / n
    for i in range(n):
        a0 = -90 - step / 2 + i * step
        d.pieslice((S // 2 - r, S // 2 - r, S // 2 + r, S // 2 + r), a0, a0 + step, fill=_hex(colors[i]),
                   outline=(255, 255, 255) if win == i else (255, 255, 255, 40), width=10 if win == i else 2)
    for i, s in enumerate(sectors):   # подписи вдоль радиуса, от центра к краю, у всех одинаково
        label = s["label"][:8]
        f = _font(54 if len(label) <= 3 else 46 if len(label) <= 5 else 38)
        tw = d.textlength(label, font=f)
        t = Image.new("RGBA", (int(tw) + 20, 80), (0, 0, 0, 0))
        ImageDraw.Draw(t).text((10, 8), label, font=f, fill=(255, 255, 255))
        t = t.rotate(90, expand=True)   # сверху вниз к центру: читается от центра к краю
        layer = Image.new("RGBA", (S, S), (0, 0, 0, 0))
        layer.alpha_composite(t, (int(S // 2 - t.width / 2), int(S // 2 - r * 0.6 - t.height / 2)))
        img.alpha_composite(layer.rotate(-i * step, resample=Image.BICUBIC))
    d.ellipse((S // 2 - r - 22, S // 2 - r - 22, S // 2 + r + 22, S // 2 + r + 22), outline=(255, 209, 102), width=10)
    for k in range(24):   # лампочки по ободу
        a = math.radians(k * 15)
        x, y = S // 2 + (r + 11) * math.cos(a), S // 2 + (r + 11) * math.sin(a)
        d.ellipse((x - 6, y - 6, x + 6, y + 6), fill=(255, 224, 102) if k % 2 else (255, 255, 255))
    return img


def _frame(disc, angle: float, bg):
    from PIL import Image, ImageDraw
    S = disc.width
    f = bg.copy()
    f.alpha_composite(disc.rotate(-angle, resample=Image.BICUBIC))
    d = ImageDraw.Draw(f)
    c = S // 2
    d.ellipse((c - 62, c - 62, c + 62, c + 62), fill=(26, 19, 56), outline=(255, 209, 102), width=8)
    d.text((c, c + 2), "B", font=_font(70), fill=(255, 209, 102), anchor="mm")
    d.polygon([(c - 30, 4), (c + 30, 4), (c, 74)], fill=(255, 209, 102), outline=(26, 19, 56))
    return f.resize((SIZE, SIZE), Image.LANCZOS).convert("RGB")


def render(sectors: list[dict], colors: list[str], win: int, jitter: float = 0.0) -> bytes:
    """GIF: колесо останавливается на секторе win. jitter в долях сектора (-0.35..0.35)."""
    from PIL import Image
    n = len(sectors)
    step = 360 / n
    disc, lit = _disc(sectors, colors), _disc(sectors, colors, win)
    bg = Image.new("RGBA", disc.size, (18, 14, 42, 255))
    final = TURNS * 360 - win * step + jitter * step
    frames = []
    total = int(SPIN_SEC * FPS)
    for k in range(total):
        p = k / (total - 1)
        e = 1 - (1 - p) ** 3   # плавное торможение
        frames.append(_frame(disc, final * e, bg))
    for k in range(int(HOLD_SEC * FPS / 4)):   # стоп: мигает подсветка
        frames.append(_frame(lit if k % 2 == 0 else disc, final, bg))
    pal = frames[-1].quantize(colors=96, method=Image.Quantize.MEDIANCUT)
    q = [fr.quantize(palette=pal, dither=Image.Dither.NONE) for fr in frames]
    durs = [int(1000 / FPS)] * total + [int(4000 / FPS)] * (len(frames) - total)
    durs[-1] = 60000   # последний кадр стоит
    buf = io.BytesIO()
    q[0].save(buf, "GIF", save_all=True, append_images=q[1:], duration=durs, loop=1, optimize=True, disposal=1)
    return buf.getvalue()


def cached(sectors: list[dict], colors: list[str], win: int) -> Path:
    DIR.mkdir(parents=True, exist_ok=True)
    path = DIR / f"{signature(sectors)}_{win}.gif"
    if not path.exists():
        path.write_bytes(render(sectors, colors, win))
    return path
