"""Общее для экономики в чате и в личке: тексты профиля и топов, кнопки."""

import time

from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup, User

from bot import config
from bot.economy import catalog, service, store
from bot.textutil import esc, full_name, mention

MEDALS = ["🥇", "🥈", "🥉"]
_card_seen: dict[tuple[int, int], float] = {}
CARD_COOLDOWN = 15                        # одну и ту же карточку в чате не чаще раза в 15 секунд


def name_of(user: User) -> str:
    return full_name(user.first_name, user.last_name, user.username)


def game_name(user: User) -> str:
    """Короткое имя для игр: @юзернейм, а если его нет, имя без @, # и меток (люди вешают в имя ники и теги)."""
    if user.username:
        return "@" + user.username
    return clean_name(full_name(user.first_name, user.last_name))


def clean_name(name: str) -> str:
    """Имя без @ника, #тегов и эмодзи-украшений, до двух слов: «🌿 Lady Bella 🔫 @x #tag» → «Lady Bella»."""
    words = [w for w in (name or "").split() if not w.startswith(("@", "#"))]
    real = [w for w in words if any(ch.isalnum() for ch in w)]
    return " ".join((real or words)[:2])[:20].strip() or "игрок"


def kb(rows: list[list[tuple]]) -> InlineKeyboardMarkup:
    """Ряды кнопок: (текст, callback или https-ссылка, стиль). Пустые ряды пропускаются."""
    return InlineKeyboardMarkup(inline_keyboard=[[
        InlineKeyboardButton(text=t, url=d, style=s[0] if s else None) if d.startswith("http") else
        InlineKeyboardButton(text=t, callback_data=d, style=s[0] if s else None) for t, d, *s in row]
        for row in rows if row])


def bar(part: float, total: float, width: int = 10) -> str:
    full = max(0, min(width, round(width * part / total))) if total else 0
    return "▰" * full + "▱" * (width - full)


async def _bank_line(user_id: int) -> str:
    """🏦 Банк в профиле: сколько в банке и кредит, если есть."""
    import time as _t

    from bot.economy import bank
    parts = []
    total = await bank.total(user_id)
    if total:
        parts.append(f"🏦 В банке: {catalog.money(total)}")
    ln = await bank.loan(user_id)
    if ln:
        parts.append(("⛔ Кредит просрочен: " if _t.time() > ln["due"] else "💳 Кредит: ") + catalog.money(ln["debt"]))
    return "\n".join(parts)


def _family_short(fam, single: str = "Не в браке") -> list[str]:
    """Семья в этом чате: брак, дом, дети, животные. single: что писать, если брака в этом чате нет."""
    from bot.economy import life
    first = (f"💍 {life.married_word(esc(clean_name(fam.spouse['name'])))} · {life.days_since(fam.since)} дн."
             if fam.spouse else f"💍 {single}")
    out = [first]
    if fam.house or fam.kids or fam.animals:   # дом, дети и питомцы одной короткой строкой, подробно в Семье
        parts = [f"{fam.house['emoji']} {fam.house['name']}"] if fam.house else []
        if fam.kids:
            parts.append(f"👶 {len(fam.kids)}")
        if fam.animals:
            parts.append(f"🐾 {len(fam.animals)}")
        out.append(" · ".join(parts))
    return out


async def _car_line(user_id: int) -> list[str]:
    """🚘 Главная машина в профиле (если машины включены для этого человека)."""
    try:
        from bot.cars import logic as cars
    except ImportError:
        return []
    if not await cars.allowed(user_id):
        return []
    car = await cars.main_car(user_id)
    return [f"{car['emoji']} {esc(car['name'])}"] if car else []


async def chat_ranks_lines(user_id: int) -> list[str]:
    """Ранги человека в чатах, где он пишет: для профиля."""
    rows = await store.my_chat_ranks(user_id, limit=3)
    if not rows:
        return ["🏅 Ранги в чатах: пока нет, пиши в чатах с ботом"]
    return ["🏅 <b>Ранги в чатах:</b>"] + [f"   • {esc(r['title'] or 'чат')[:30]}: {r['level']} · "
                                          f"{catalog.title_for(r['level'])}" for r in rows]


async def profile_values(user: User, chat_id: int = 0) -> dict:
    """Подстановки для карточек профиля (шаблоны eco_profile и eco_card, меняются в админке)."""
    from bot import db
    from bot.economy import life
    name = name_of(user)
    w = await store.wallet(user.id, name)
    lvl = w["level"]
    lo, hi = catalog.xp_for(lvl), catalog.xp_for(lvl + 1)
    fam = await life.family(user.id, chat_id, name)
    perks = await db.get_perks(user.id)
    vals = {"ник": mention(user.id, name), "деньги": catalog.money(w["coins"]), "уровень": lvl,
            "звание": catalog.title_for(lvl), "место": await store.global_place(user.id),
            "прогресс": f"{bar(w['xp'] - lo, hi - lo, 8)} {w['xp'] - lo}/{hi - lo}",
            "бонус": (f"можно забрать 🎁 (+{catalog.money(service.next_bonus(w['streak'] if w['bonus_day'] else 0, lvl))})"
                      if service.bonus_ready(w) else f"забран ✅, серия {w['streak']} дн."),
            "семья": "\n".join(_family_short(fam) + await _car_line(user.id)),
            "банк": await _bank_line(user.id),   # брак один на все чаты: в чате и в личке одно и то же
            "плюшки": catalog.perks_text(catalog.perks_for(lvl)),
            "ранги": "\n".join(await chat_ranks_lines(user.id)),
            "ник_навсегда": "✨ Свой ник: навсегда ✅" if perks and perks["look_forever"] else ""}
    tips = []
    if not chat_id and config.IS_MAIN and not config.LITE:   # 🎁 рефералы видно прямо в профиле
        from bot.services import referral
        rw = await referral.wallet(user.id)
        tips.append(f"🎁 Рефералы: баланс <b>{rw['balance']:g}$</b> · пригласил {rw['invited']}")
    no_stk, no_nick = not w["sticker"], not (perks and perks["look_forever"])
    if no_stk or no_nick:   # одна строка вместо двух
        what = "стикер и ник" if no_stk and no_nick else "стикер профиля" if no_stk else "свой ник"
        tips.append(f"💡 Поставь {what} в 🎨 Оформление")
    vals["подсказки"] = "\n".join(tips)
    from bot.economy import work
    vals["работа"] = await work.status(user.id)
    if chat_id:
        r = await store.chat_rank(chat_id, user.id, name)
        place, total = await store.chat_rank_place(chat_id, user.id)
        clo, chi = catalog.xp_for(r["level"]), catalog.xp_for(r["level"] + 1)
        vals.update({"ранг": r["level"], "звание_ранга": catalog.title_for(r["level"]),
                     "место_в_чате": f" · {place} место из {total}" if r["xp"] else "",
                     "прогресс_ранга": f"{bar(r['xp'] - clo, chi - clo)} {r['xp'] - clo}/{chi - clo}"})
    return vals


def _tidy(text: str) -> str:
    """Пустые подстановки не оставляют лишних пустых строк."""
    import re
    return re.sub(r"\n{3,}", "\n\n", text).strip()


async def profile_text(user: User) -> str:
    from bot.services import texts
    return _tidy(await texts.render("eco_profile", **await profile_values(user)))


async def sticker_of(user_id: int) -> str:
    return (await store.wallet(user_id))["sticker"]


async def rank_card(chat_id: int, user: User) -> str:
    """Для чата: ранг в этом чате, общий уровень, деньги и семья (шаблон eco_card)."""
    from bot.services import texts
    card = _tidy(await texts.render("eco_card", **await profile_values(user, chat_id)))
    if chat_id:   # в чате: главные команды денег под карточкой, остальные в /baksi
        card += "\n\n<i>/bonus бонус · /work работа · семья · /top топы · /baksi все команды</i>"
    return card


def card_allowed(chat_id: int, user_id: int) -> bool:
    """Защита от спама карточками в чате."""
    now = time.time()
    if now - _card_seen.get((chat_id, user_id), 0) < CARD_COOLDOWN:
        return False
    _card_seen[(chat_id, user_id)] = now
    if len(_card_seen) > 5000:
        _card_seen.clear()
    return True


TOPS = {"rich": "💵 <b>Богачи чата</b>", "ranks": "🏅 <b>Ранги этого чата</b>",
        "global": "🌍 <b>Общий топ: все чаты с ботом</b>"}


async def top_text(chat_id: int, kind: str) -> str:
    """rich: монеты среди людей чата; ranks: ранг в этом чате; global: общий уровень во всех чатах."""
    rows = await {"rich": store.rich_top, "ranks": store.chat_rank_top}[kind](chat_id) if kind != "global" \
        else await store.global_top()
    title = TOPS[kind]
    if not rows:
        return f"{title}\n\nПока пусто. Пишите в чат, монеты и опыт капают сами."
    lines = [title, ""]
    for i, r in enumerate(rows):
        place = MEDALS[i] if i < 3 else f"{i + 1}."
        value = catalog.money(r["coins"]) if kind == "rich" else f"{r['level']} · {catalog.title_for(r['level'])}"
        lines.append(f"{place} {mention(r['user_id'], r['name'])}: <b>{value}</b>")
    return "\n".join(lines)


async def marriages_text(chat_id: int | None) -> str:
    """Топ-10 пар: самые долгие в чате или во всех чатах, с детьми и датой свадьбы."""
    from datetime import datetime

    from bot.economy import life
    rows = await store.marriages_top(chat_id)
    title = "💍 <b>Топ-10 пар чата</b>" if chat_id else "🌍 <b>Топ-10 пар всех чатов</b>"
    if not rows:
        return f"{title}\n\nПока никто не женат. Сделай предложение: /marry ответом на сообщение"
    lines = [title]
    for i, r in enumerate(rows):   # пара жирным, ниже детали, между парами пустая строка
        place = MEDALS[i] if i < 3 else f"{i + 1}."
        info = [f"⏳ {life.days_since(r['since'])} дн."]
        if r["kids"]:
            info.append(f"👶 {r['kids']}")
        info.append("с " + datetime.fromtimestamp(r["since"], config.TZ).strftime("%d.%m.%y"))
        if not chat_id:
            info.append("💬 " + esc(short_title(r["title"])))
        lines.append(f"\n{place} <b>{mention(r['a'], clean_name(r['a_name']))} 💞 "
                     f"{mention(r['b'], clean_name(r['b_name']))}</b>\n{' · '.join(info)}")
    return "\n".join(lines) + "\n\n<i>💍 /marry ответом: предложение</i>"


def short_title(title: str) -> str:
    """Название чата коротко: без эмодзи по краям и не длиннее 16 символов."""
    t = " ".join((title or "чат").split())
    while t and not (t[0].isalnum()):
        t = t[1:].lstrip()
    while t and not (t[-1].isalnum() or t[-1] in ".)"):
        t = t[:-1].rstrip()
    t = t or "чат"
    return t if len(t) <= 16 else t[:15].rstrip() + "…"


def marriages_kb(chat_id: int | None):
    """Кнопки под топом пар: выбранная подсвечена."""
    return kb([[("💍 Этот чат", "eco:marr", "primary" if chat_id else ""),
                ("🌍 Все чаты", "eco:marrg", "" if chat_id else "primary")]])


TOPS_KB_ROWS = [[("🏅 Ранги чата", "eco:ranks"), ("🌍 Общий топ", "eco:global")],
                [("💍 Пары", "eco:marr"), ("💵 Богачи", "eco:rich")],   # Пары: внутри «Этот чат» и «Все чаты»
                [("💜 Репутация", "gm:rep_top"), ("🧠 Викторина", "gm:quiz_top")],
                [("🏦 Банк", "eco:bank"), ("🎲 Кости", "eco:dice")]]


EARN_TEXT = (
    "💡 <b>Как заработать 💵</b>\n\n"
    "💬 Пиши в чатах с {bot}: за сообщения капают 💵 и опыт\n"
    f"🎁 Бонус дня: от {catalog.num(catalog.BONUS_BASE)} до {catalog.money(catalog.BONUS_MAX)}, растёт за серию дней\n"
    "🆙 Новый уровень: награда, чем выше, тем больше\n"
    f"🏅 Топ-3 недели в чате: {catalog.num(catalog.WEEKLY_PRIZES[0])}, {catalog.num(catalog.WEEKLY_PRIZES[1])} и "
    f"{catalog.money(catalog.WEEKLY_PRIZES[2])}\n"
    "💼 Работа: <b>/work</b> раз в 4 часа, профессия <b>/job</b>\n"
    "🏠 Свой дом: до +10% к доходу, Профиль → 👨‍👩‍👧 Семья\n"
    "⚔️ Дуэль в кости: ответь сопернику <b>/dice 1000</b>\n"
    "🏦 Банк: вклады до +45%, сейф от ограблений, Профиль → 🏦 Банк\n"
    "💳 Пополнить: Профиль → 🛒 Магазин → 💳 Монеты\n\n"
    "Кошелёк общий во всех чатах"
)
