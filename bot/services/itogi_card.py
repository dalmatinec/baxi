"""🎁 Итоги года всего чата: новогодняя картинка (гирлянда, снег, сияние). Приходит в каждый чат 31 декабря
в 20:00, админы могут вызвать её раньше: «итоги чата»."""

import asyncio
import io
import logging
from collections import Counter
from datetime import datetime

from aiogram import Bot
from aiogram.types import BufferedInputFile

from bot import config, db
from bot.services import itogi

try:
    from PIL import Image, ImageDraw, ImageFilter
except ImportError:
    Image = None

log = logging.getLogger(__name__)
W, H, PAD = 1080, 1350, 72
GOLD, WHITE, MUTED = (255, 209, 102), (255, 255, 255), (205, 214, 235)
BULBS = [(255, 209, 102), (239, 71, 111), (76, 201, 240), (6, 214, 160)]
SEND_AT = (12, 31, 20)   # месяц, день, час


async def chat_stats(chat_id: int) -> dict | None:
    rows = await db.fetch_all("SELECT day, user_id, name, msgs, laughs FROM daily_stats "
                              "WHERE chat_id = ? AND day >= ? AND day < ?", (chat_id, itogi.START, itogi.END))
    if not rows:
        return None
    msgs, laughs, names = Counter(), Counter(), {}
    for r in rows:
        msgs[r["user_id"]] += r["msgs"]
        laughs[r["user_id"]] += r["laughs"]
        names[r["user_id"]] = r["name"] or names.get(r["user_id"], "")
    couples = await db.fetch_all("SELECT user1, user2 FROM couples WHERE chat_id = ? AND day >= ? AND day < ?",
                                 (chat_id, itogi.START, itogi.END))
    pair = Counter(tuple(sorted((c["user1"], c["user2"]))) for c in couples).most_common(1)
    start = datetime(itogi.YEAR, 1, 1, tzinfo=config.TZ).timestamp()
    end = datetime(itogi.YEAR + 1, 1, 1, tzinfo=config.TZ).timestamp()
    weds = await db.fetch_all("SELECT COUNT(*) AS n FROM eco_marriages WHERE chat_id = ? AND since >= ? AND since < ?",
                              (chat_id, start, end))
    top = await db.fetch_all("SELECT name, text, total FROM msg_reacts WHERE chat_id = ? AND ts >= ? AND ts < ? "
                             "AND text != '' ORDER BY total DESC LIMIT 1", (chat_id, start, end))
    chat = await db.get_chat(chat_id)
    funny = laughs.most_common(1)
    return {
        "chat": (chat["title"] if chat else "") or "наш чат",
        "since": itogi.day_text(min(r["day"] for r in rows)),
        "total": sum(msgs.values()), "people": len(msgs),
        "top": [(names.get(u, "") or "кто-то", n) for u, n in msgs.most_common(3)],
        "pair": (f"{names.get(pair[0][0][0], '') or 'кто-то'} и {names.get(pair[0][0][1], '') or 'кто-то'}"
                 if pair else ""),
        "funny": (names.get(funny[0][0], ""), funny[0][1]) if funny and funny[0][1] else ("", 0),
        "weddings": (weds[0]["n"] // 2) if weds else 0,
        "top_msg": (top[0]["text"], top[0]["total"], top[0]["name"]) if top else ("", 0, ""),
    }


def _num(n: int) -> str:
    return f"{n:,}".replace(",", " ")


def _background():
    img = Image.new("RGB", (W, H))
    d = ImageDraw.Draw(img)
    top, bottom = (14, 22, 66), (6, 8, 26)
    for y in range(H):
        t = y / H
        d.line([(0, y), (W, y)], fill=tuple(round(top[i] + (bottom[i] - top[i]) * t) for i in range(3)))
    glow = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    g = ImageDraw.Draw(glow)
    g.ellipse((-320, -300, 640, 520), fill=(27, 77, 255, 120))
    g.ellipse((W - 420, 420, W + 340, 1120), fill=(201, 24, 74, 95))
    g.ellipse((80, H - 420, 860, H + 280), fill=(6, 167, 125, 90))
    glow = glow.filter(ImageFilter.GaussianBlur(120))
    img = img.convert("RGBA")
    img.alpha_composite(glow)
    snow = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    s = ImageDraw.Draw(snow)
    for i in range(90):   # снег: всегда в одних местах, разного размера и яркости
        x, y, r = (i * 389) % W, (i * 613 + 37) % H, 2 + i % 4
        s.ellipse((x - r, y - r, x + r, y + r), fill=(255, 255, 255, 60 + (i * 37) % 140))
    img.alpha_composite(snow)
    lamps = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    ld = ImageDraw.Draw(lamps)
    pts = [(x, 26 + 34 * abs(((x / W) * 4) % 2 - 1)) for x in range(0, W + 1, 6)]
    ld.line(pts, fill=(45, 106, 79, 255), width=5)
    halo = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    hd = ImageDraw.Draw(halo)
    for i, x in enumerate(range(40, W, 90)):
        y = 26 + 34 * abs(((x / W) * 4) % 2 - 1) + 16
        c = BULBS[i % len(BULBS)]
        hd.ellipse((x - 26, y - 26, x + 26, y + 26), fill=c + (140,))
        ld.ellipse((x - 11, y - 14, x + 11, y + 14), fill=c + (255,))
    img.alpha_composite(halo.filter(ImageFilter.GaussianBlur(14)))
    img.alpha_composite(lamps)
    return img


def _panel(img, box, alpha: int = 30, fill=(255, 255, 255)) -> None:
    layer = Image.new("RGBA", img.size, (0, 0, 0, 0))
    ImageDraw.Draw(layer).rounded_rectangle(box, 32, fill=fill + (alpha,), outline=(255, 255, 255, 50), width=2)
    img.alpha_composite(layer)


def _wrap(d, text: str, font, width: int, lines: int) -> list[str]:
    out, cur = [], ""
    for word in text.split():
        test = (cur + " " + word).strip()
        if d.textlength(test, font=font) <= width:
            cur = test
        else:
            out.append(cur)
            cur = word
        if len(out) == lines:
            break
    if len(out) < lines and cur:
        out.append(cur)
    if len(out) == lines and " ".join(out) != " ".join(text.split()):
        out[-1] = out[-1].rstrip(" .,") + "…"
    return out


def render(s: dict) -> bytes | None:
    if Image is None:
        return None
    from bot.economy.cards import _clean, _fit, _font
    img = _background()
    d = ImageDraw.Draw(img)
    y = 120
    d.text((PAD, y), f"ИТОГИ {itogi.YEAR}", font=_font(36), fill=GOLD)
    name, size = _fit(d, _clean(s["chat"]) or "Наш чат", 88, W - 2 * PAD)
    d.text((PAD, y + 48), name, font=_font(size), fill=WHITE)
    y += 180
    col = (W - 2 * PAD - 24) // 2
    for i, (label, value) in enumerate((("Сообщений", _num(s["total"])), ("Свадеб за год", str(s["weddings"])))):
        x = PAD + i * (col + 24)
        _panel(img, (x, y, x + col, y + 150))
        d.text((x + 32, y + 26), label, font=_font(30, False), fill=MUTED)
        d.text((x + 32, y + 66), value, font=_font(58), fill=WHITE)
    y += 180
    rows = s["top"]
    _panel(img, (PAD, y, W - PAD, y + 90 + 64 * len(rows)))
    d.text((PAD + 32, y + 26), "Самые болтливые", font=_font(32), fill=GOLD)
    for i, (who, n) in enumerate(rows):
        yy = y + 86 + i * 64
        who_t, ws = _fit(d, f"{i + 1}. {_clean(who) or 'кто-то'}", 38, W - 2 * PAD - 300)
        d.text((PAD + 32, yy), who_t, font=_font(ws), fill=WHITE)
        t = _num(n)
        d.text((W - PAD - 32 - d.textlength(t, font=_font(38)), yy), t, font=_font(38), fill=WHITE)
    y += 120 + 64 * len(rows)
    tiles = [("Пара года", _clean(s["pair"])), ("Главный юморист",
                                                 f"{_clean(s['funny'][0])}, {s['funny'][1]} раз" if s["funny"][1] else "")]
    tiles = [t for t in tiles if t[1]]
    for i, (label, value) in enumerate(tiles):
        x = PAD + i * (col + 24)
        w = col if len(tiles) == 2 else W - 2 * PAD
        _panel(img, (x, y, x + w, y + 150))
        d.text((x + 32, y + 26), label, font=_font(30, False), fill=MUTED)
        v, vs = _fit(d, value, 40, w - 64)
        d.text((x + 32, y + 72), v, font=_font(vs), fill=WHITE)
    if tiles:
        y += 180
    text, total, _who = s["top_msg"]
    text = _clean(text)
    if text and y < H - 330:
        lines = _wrap(d, text, _font(40), W - 2 * PAD - 64, 2)
        _panel(img, (PAD, y, W - PAD, y + 104 + 52 * len(lines)), alpha=245)
        d.text((PAD + 32, y + 26), f"Сообщение года · {total} реакций", font=_font(30), fill=(194, 65, 12))
        for i, line in enumerate(lines):
            d.text((PAD + 32, y + 76 + i * 52), line, font=_font(40), fill=(29, 27, 46))
    foot = f"С Новым годом! Статистика с {s['since']}, с момента как Бакси в чате"
    f, fs = _fit(d, foot, 28, W - 2 * PAD, bold=False)
    d.text(((W - d.textlength(f, font=_font(fs, False))) / 2, H - 70), f, font=_font(fs, False), fill=MUTED)
    out = io.BytesIO()
    img.convert("RGB").save(out, "JPEG", quality=90)
    return out.getvalue()


async def render_for(chat_id: int) -> tuple[bytes | None, str]:
    s = await chat_stats(chat_id)
    if not s or s["total"] < 50:
        return None, ""
    img = await asyncio.to_thread(render, s)
    caption = (f"🎄 <b>Итоги {itogi.YEAR}</b>\n\nЗа год в чате {_num(s['total'])} сообщений от {s['people']} человек. "
               "Жми кнопку, чтобы посмотреть свои итоги")
    return img, caption


async def send_all(bot: Bot) -> int:
    from bot.handlers.itogi import button
    me = await bot.me()
    sent = 0
    for chat in await db.list_chats():
        if not (chat["approved"] and chat["active"]):
            continue
        try:
            img, caption = await render_for(chat["chat_id"])
            if img:
                await bot.send_photo(chat["chat_id"], BufferedInputFile(img, "itogi.jpg"), caption=caption,
                                     parse_mode="HTML", reply_markup=button(me.username, chat["chat_id"]))
                sent += 1
        except Exception as exc:
            log.warning("Итоги года не ушли в %s: %s", chat["chat_id"], exc)
        await asyncio.sleep(1.5)
    return sent


async def run_scheduler(bot: Bot) -> None:
    """31 декабря в 20:00 итоги чата приходят во все чаты, один раз. После 2026 года не запускается."""
    if config.LITE or not itogi.year_open():
        return
    while True:
        try:
            now = datetime.now(config.TZ)
            key = f"itogi_chat_sent:{itogi.YEAR}"
            if (now.year, now.month, now.day) == (itogi.YEAR, SEND_AT[0], SEND_AT[1]) and now.hour >= SEND_AT[2] \
                    and not await db.kv_get(key):
                await db.kv_set(key, "1")
                n = await send_all(bot)
                from bot import notify
                await notify.owners(bot, f"🎄 Итоги года ушли в {n} чатов")
        except Exception:
            log.exception("Итоги года: рассылка")
        await asyncio.sleep(300)
