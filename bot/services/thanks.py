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
    return [c for c in await db.list_chats() if c["approved"] and c["active"] and c["ads"]]


async def recipients(chat_ids: list[int]) -> dict[int, str]:
    """Кто писал в этих чатах за последние 30 дней: user_id → имя."""
    if not chat_ids:
        return {}
    since = (date.today() - timedelta(days=DAYS)).isoformat()
    rows = await db.fetch_all(
        f"SELECT user_id, MAX(name) AS name FROM daily_stats WHERE day >= ? AND chat_id IN ({','.join('?' * len(chat_ids))}) "
        "GROUP BY user_id", (since, *chat_ids))
    return {r["user_id"]: r["name"] or "" for r in rows if r["user_id"] > 0}


def render(members: int, chats: int, amount: int) -> bytes | None:
    try:
        from PIL import Image, ImageDraw
    except ImportError:
        return None
    from bot.economy.cards import _font
    from bot.services.itogi_card import GOLD, MUTED, WHITE, W, _background, _panel
    img = _background()
    d = ImageDraw.Draw(img)
    try:
        art = Image.open(ART).convert("RGB").resize((470, 470), Image.LANCZOS)
        mask = Image.new("L", art.size, 0)
        ImageDraw.Draw(mask).rounded_rectangle((0, 0, 470, 470), 60, fill=255)
        _panel(img, ((W - 470) // 2 - 10, 120, (W + 470) // 2 + 10, 600), alpha=40)
        img.paste(art, ((W - 470) // 2, 130), mask)
    except Exception:
        pass
    d = ImageDraw.Draw(img)

    def center(text, y, size, fill, bold=True):
        f = _font(size, bold)
        d.text(((W - d.textlength(text, font=f)) / 2, y), text, font=f, fill=fill)
    center("НАС УЖЕ", 640, 44, MUTED)
    center(num(members), 690, 150, GOLD)
    center(f"участников в {chats} чатах", 860, 40, WHITE, False)
    center("Спасибо, что вы с Бакси!", 930, 52, WHITE)
    _panel(img, (110, 1040, W - 110, 1200), alpha=245)
    f1, f2 = _font(32, False), _font(54)
    d.text(((W - d.textlength("Подарок каждому", font=f1)) / 2, 1060), "Подарок каждому", font=f1, fill=(194, 65, 12))
    t = f"+{num(amount)} монет"
    d.text(((W - d.textlength(t, font=f2)) / 2, 1110), t, font=f2, fill=(29, 27, 46))
    center("satpaev.ceo", 1270, 28, MUTED, False)
    out = io.BytesIO()
    img.convert("RGB").save(out, "JPEG", quality=90)
    return out.getvalue()


def caption(members: int, chats: int, amount: int) -> str:
    return (f"🎉 <b>Нас уже {num(members)}!</b>\n\n"
            f"Бакси живёт в {chats} чатах, и это всё благодаря вам. Спасибо, что общаетесь, играете и спорите "
            "с котом 😼\n\n"
            f"🎁 В честь этого каждому, кто писал в чате за последний месяц, <b>+{num(amount)} 💵</b> на кошелёк. "
            "Уже начислено!\nПроверить: /baksi")


async def preview(amount: int) -> tuple[bytes | None, str, int, int]:
    reach = await db.reach()
    chats = await targets()
    img = await asyncio.to_thread(render, reach["members"], reach["chats"], amount)
    people = await recipients([c["chat_id"] for c in chats])
    return img, caption(reach["members"], reach["chats"], amount), len(chats), len(people)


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
                await bot.send_photo(c["chat_id"], BufferedInputFile(img, "thanks.jpg"), caption=text, parse_mode="HTML")
            else:
                await bot.send_message(c["chat_id"], text, parse_mode="HTML")
            sent += 1
        except Exception as exc:
            log.info("Раздача не ушла в %s: %s", c["chat_id"], exc)
        await asyncio.sleep(1.5)
    return sent, len(people)
