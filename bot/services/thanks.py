"""🎉 Праздничная раздача: красивая карточка «Нас уже N!» во все чаты с рекламой и монеты каждому, кто писал
в этих чатах за последние 30 дней (каждому один раз, кошелёк общий). Запускает владелец:
/admin → Реклама → 🎉 Раздача (предпросмотр, сумма, подтверждение)."""

import asyncio
import io
import logging
from datetime import date, timedelta

from aiogram import Bot
from aiogram.types import BufferedInputFile

from bot import db

log = logging.getLogger(__name__)
AMOUNTS = (1000, 5000, 10000, 20000)
DAYS = 30
ART = "site/img/baxi-art.jpg"


def num(n: int) -> str:
    return f"{n:,}".replace(",", " ")


async def targets() -> list:
    """Все одобренные живые чаты (и где реклама выключена тоже: это благодарность, а не реклама)."""
    return [c for c in await db.list_chats() if c["approved"] and c["active"]]


def site_kb():
    from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup
    return InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="🌐 Сайт Бакси",
                                                                       url="https://satpaev.ceo/baxi")]])


async def recipients(chat_ids: list[int]) -> dict[int, str]:
    """Кто писал в этих чатах за последние 30 дней: user_id → имя."""
    if not chat_ids:
        return {}
    since = (date.today() - timedelta(days=DAYS)).isoformat()
    rows = await db.fetch_all(
        f"SELECT user_id, MAX(name) AS name FROM daily_stats WHERE day >= ? AND chat_id IN ({','.join('?' * len(chat_ids))}) "
        "GROUP BY user_id", (since, *chat_ids))
    return {r["user_id"]: r["name"] or "" for r in rows if r["user_id"] > 0}


def render(members: int, chats: int, amount: int, talked: int = 0) -> bytes | None:
    """Карточка: кот в золотом круге с сиянием, конфетти, большое число, плашки, подарок и адрес сайта."""
    try:
        from PIL import Image, ImageDraw, ImageFilter
    except ImportError:
        return None
    import random

    from bot.economy.cards import _font
    from bot.services.itogi_card import GOLD, MUTED, WHITE, W, _background, _panel
    img = _background()
    cx, cy, r = W // 2, 400, 230
    glow = Image.new("RGBA", img.size, (0, 0, 0, 0))
    ImageDraw.Draw(glow).ellipse((cx - r - 70, cy - r - 70, cx + r + 70, cy + r + 70), fill=(140, 80, 255, 150))
    img.alpha_composite(glow.filter(ImageFilter.GaussianBlur(60)))
    conf = Image.new("RGBA", img.size, (0, 0, 0, 0))
    rnd = random.Random(5)
    colors = [(255, 209, 102), (239, 71, 111), (6, 214, 160), (76, 201, 240), (199, 125, 255)]
    for _ in range(70):   # конфетти вокруг кота
        x, y = rnd.randint(60, W - 60), rnd.randint(110, 700)
        if (x - cx) ** 2 + (y - cy) ** 2 < (r + 40) ** 2:
            continue
        w, h, c = rnd.randint(10, 22), rnd.randint(5, 10), rnd.choice(colors)
        piece = Image.new("RGBA", (w, h), c + (230,)).rotate(rnd.randint(0, 180), expand=True)
        conf.alpha_composite(piece, (x, y))
    img.alpha_composite(conf)
    d = ImageDraw.Draw(img)
    d.ellipse((cx - r - 14, cy - r - 14, cx + r + 14, cy + r + 14), fill=(240, 180, 40))
    d.ellipse((cx - r - 6, cy - r - 6, cx + r + 6, cy + r + 6), fill=(255, 226, 130))
    try:
        art = Image.open(ART).convert("RGB").resize((2 * r, 2 * r), Image.LANCZOS)
        mask = Image.new("L", art.size, 0)
        ImageDraw.Draw(mask).ellipse((0, 0, 2 * r, 2 * r), fill=255)
        img.paste(art, (cx - r, cy - r), mask)
    except Exception:
        d.ellipse((cx - r, cy - r, cx + r, cy + r), fill=(40, 20, 80))
    d = ImageDraw.Draw(img)
    rib = "В ЧАТАХ С БАКСИ"
    f = _font(34)
    tw = d.textlength(rib, font=f)
    d.rounded_rectangle((cx - tw / 2 - 30, cy + r - 6, cx + tw / 2 + 30, cy + r + 50), 28, fill=(239, 71, 111))
    d.text((cx - tw / 2, cy + r + 2), rib, font=f, fill=WHITE)

    def center(text, y, size, fill, bold=True):
        ff = _font(size, bold)
        d.text(((W - d.textlength(text, font=ff)) / 2, y), text, font=ff, fill=fill)
    big = num(members)
    shadow = Image.new("RGBA", img.size, (0, 0, 0, 0))
    fb = _font(170)
    ImageDraw.Draw(shadow).text(((W - d.textlength(big, font=fb)) / 2, 690), big, font=fb, fill=(255, 190, 60, 200))
    img.alpha_composite(shadow.filter(ImageFilter.GaussianBlur(18)))
    d = ImageDraw.Draw(img)
    center(big, 690, 170, GOLD)
    col = (W - 2 * 110 - 24) // 2
    for i, (label, value) in enumerate((("чатов", str(chats)), ("уже общались с Бакси", num(talked)))):
        x = 110 + i * (col + 24)
        _panel(img, (x, 900, x + col, 1010), alpha=34)
        d = ImageDraw.Draw(img)
        fv, fl = _font(46), _font(28, False)
        d.text((x + (col - d.textlength(value, font=fv)) / 2, 914), value, font=fv, fill=WHITE)
        d.text((x + (col - d.textlength(label, font=fl)) / 2, 968), label, font=fl, fill=MUTED)
    center("Спасибо, что вы с Бакси!", 1040, 50, WHITE)
    _panel(img, (110, 1120, W - 110, 1250), alpha=245)
    d = ImageDraw.Draw(img)
    gx, gy = 170, 1150   # коробка с подарком
    d.rounded_rectangle((gx, gy + 18, gx + 74, gy + 78), 8, fill=(214, 40, 70))
    d.rectangle((gx - 4, gy + 8, gx + 78, gy + 30), fill=(239, 71, 111))
    d.rectangle((gx + 30, gy + 8, gx + 44, gy + 78), fill=(255, 209, 102))
    d.ellipse((gx + 10, gy - 8, gx + 37, gy + 14), outline=(255, 209, 102), width=6)
    d.ellipse((gx + 37, gy - 8, gx + 64, gy + 14), outline=(255, 209, 102), width=6)
    d.text((290, 1138), "Подарок каждому", font=_font(30, False), fill=(194, 65, 12))
    d.text((290, 1178), f"+{num(amount)} монет", font=_font(52), fill=(29, 27, 46))
    site = "satpaev.ceo/baxi"
    fs = _font(30)
    sw = d.textlength(site, font=fs)
    d.rounded_rectangle((cx - sw / 2 - 28, 1278, cx + sw / 2 + 28, 1326), 24, fill=(124, 58, 237))
    d.text((cx - sw / 2, 1284), site, font=fs, fill=WHITE)
    out = io.BytesIO()
    img.convert("RGB").save(out, "JPEG", quality=92)
    return out.getvalue()


def caption(members: int, chats: int, amount: int, talked: int = 0) -> str:
    return (f"🎉 <b>Бакси уже в {chats} чатах, где {num(members)} человек!</b>\n\n"
            + (f"{num(talked)} из вас уже общались с котом лично. " if talked else "")
            + "Спасибо, что болтаете, играете и спорите с Бакси 😼\n\n"
            f"🎁 В честь этого каждому, кто писал в чате за последний месяц, <b>+{num(amount)} 💵</b> на кошелёк. "
            "Уже начислено!\nПроверить: /baksi\n\n"
            "<i>🎄 Монеты можно потратить на украшение ёлки вашего чата: напишите ёлка или /tree</i>")


async def preview(amount: int) -> tuple[bytes | None, str, int, int]:
    reach = await db.reach()
    chats = await targets()
    talked = await db.people_count()
    img = await asyncio.to_thread(render, reach["members"], reach["chats"], amount, talked)
    people = await recipients([c["chat_id"] for c in chats])
    text = await db.kv_get("thanks_text") or caption(reach["members"], reach["chats"], amount, talked)
    return img, text, len(chats), len(people)


async def run(bot: Bot, amount: int) -> tuple[int, int]:
    """Начислить монеты и разослать карточку. Возвращает (сколько чатов, сколько людей)."""
    from bot.economy import store
    chats = await targets()
    people = await recipients([c["chat_id"] for c in chats])
    for uid, name in people.items():
        try:
            await store.add_coins(uid, amount, name)
        except Exception:
            log.exception("Раздача: монеты %s", uid)
    img, text, _, _ = await preview(amount)
    sent = 0
    for c in chats:
        try:
            if img:
                await bot.send_photo(c["chat_id"], BufferedInputFile(img, "thanks.jpg"), caption=text, parse_mode="HTML",
                                     reply_markup=site_kb())
            else:
                await bot.send_message(c["chat_id"], text, parse_mode="HTML", reply_markup=site_kb())
            sent += 1
        except Exception as exc:
            log.info("Раздача не ушла в %s: %s", c["chat_id"], exc)
        await asyncio.sleep(1.5)
    return sent, len(people)
