"""👨‍👩‍👧 Семья: брак, дом, дети и питомцы. Брак один на все чаты (логика: bot/economy/life.py, цифры: catalog.py,
тексты: services/texts.py).

В чате: семья или /family (ответом: чужая), /marry (ответом), /divorce, /baby (хотим ребёнка), /name Имя,
/house или дом: свой дом со стикером (без дома: кнопка в личку), /pets питомцы. Магазин ника, стикера и монет в личке (/shop).
В личке: Профиль → 👨‍👩‍👧 Семья или 🛒 Магазин → 🏠 Дома, 🐾 Питомцы.
Кнопки lf:<хозяин>:<действие>[:<что>]: в чате нажимает только тот, кто открыл меню. Ускорить и Дать имя
(владелец 0) жмёт любой из родителей. Имена детям и питомцам пишут ответом на сообщение бота (в личке просто текстом)."""

import logging
import random
import re
import time

from aiogram import Bot, F, Router
from aiogram.types import CallbackQuery, Message, User

from bot import db
from bot.economy import catalog, hooks, life, store
from bot.handlers.economy.common import kb, name_of
from bot.middlewares import GROUPS
from bot.services import texts
from bot.services.out import say, thread_of
from bot.textutil import esc, mention

log = logging.getLogger(__name__)
router = Router(name="economy_life")

_TAIL = r"(@\w+)?\s*[!?.]*\s*$"
COMMANDS = [
    ("marry", re.compile(r"^\s*(/marry|/свадьба)" + _TAIL, re.I)),
    ("family", re.compile(r"^\s*(/family|моя семья|семья)" + _TAIL, re.I)),
    ("divorce", re.compile(r"^\s*(/divorce)" + _TAIL, re.I)),
    ("baby", re.compile(r"^\s*(/baby|хотим ребёнка|хотим ребенка)" + _TAIL, re.I)),
    ("name", re.compile(r"^\s*/name(@\w+)?\s+\S.{0,29}$", re.I)),
    ("house", re.compile(r"^\s*(/houses?|дом|мой дом)" + _TAIL, re.I)),   # в чате: свой дом; список домов в личке
    ("pets", re.compile(r"^\s*(/pets)" + _TAIL, re.I)),
    ("shop", re.compile(r"^\s*(/shop|магазин)" + _TAIL, re.I)),
]

# имя ждём ответом на это сообщение: (чат, сообщение) → (что, id, кто может назвать, до когда)
PENDING: dict[tuple[int, int], tuple[str, int, tuple[int, ...], float]] = {}
NOT_YOURS = "Это не твоё меню"
_ORIGIN: dict[int, str] = {}   # откуда открыли дома и питомцев: s магазин в личке, иначе семья (кнопка Назад)
DIVORCE_JOKES = [
    "{дней} дн. брака. Кольца можно сдать в ломбард, курс сегодня так себе",
    "{дней} дн. вместе. Чат держится, а вот семья нет",
    "{дней} дн. брака, рекорд чата пока держится. Кто следующий?",
    "ну что ж, {дней} дн. счастья тоже счастье. Бакси выпьет за вас чаю",
    "{дней} дн. брака. Бакси предупреждал, что ипотека и любовь плохо сочетаются",
]


def match(text: str) -> str | None:
    for name, rx in COMMANDS:
        if rx.match(text or ""):
            return name
    return None


def _arg(text: str) -> str:
    m = re.match(r"^\s*/name(@\w+)?\s+(.{1,30})$", text or "", re.I)
    return m.group(2).strip() if m else ""


async def life_filter(message: Message, chat_row=None) -> dict | bool:
    if not hooks.enabled(chat_row) or not message.from_user:
        return False
    found = match(message.text or "")
    return {"lifecmd": found} if found else False


def _gen(w) -> str:
    """Имя в родительном падеже не склоняем: «семья Лены» бот не угадает, пишем «семья: Лена»."""
    return mention(w["user_id"], w["name"])


def _cb(owner: int, action: str, arg: str | int = "") -> str:
    return f"lf:{owner}:{action}" + (f":{arg}" if arg != "" else "")


# ---------- экраны (одни и те же в чате и в личке) ----------

def _back(owner: int, in_chat: bool) -> tuple:
    if not in_chat and _ORIGIN.get(owner) == "s":
        return ("⬅️ Назад", "pf:shop")
    return ("⬅️ Назад", _cb(owner, "home"))


async def home_screen(owner: int, name: str, in_chat: bool, chat_id: int = 0) -> tuple[str, list]:
    """Карточка семьи и кнопки: Дома, Питомцы / Дети, Магазин / Закрыть (в чате) или Профиль (в личке)."""
    _ORIGIN.pop(owner, None)   # из семьи «Назад» в домах и питомцах ведёт обратно в семью
    text = await family_text(owner, name, chat_id)
    if in_chat:   # команды семьи: подсказка здесь, а не в общем меню команд
        text += "\n\n<i>💍 /marry ответом · 👶 /baby\n🏠 дом · 🐾 /pets · 💔 /divorce</i>"
    shop = ("🛒 Магазин", _cb(owner, "shop")) if in_chat else ("🛒 Магазин", "pf:shop")
    rows = [[("🏠 Дома", _cb(owner, "houses")), ("🐾 Питомцы", _cb(owner, "pets"))],
            [("👶 Дети", _cb(owner, "kids")), shop],
            [("✖️ Закрыть", _cb(owner, "x"))] if in_chat else [("⬅️ Профиль", "pf:home")]]
    return text, rows


def _places(n: int, kids: bool) -> str:
    if kids and n == 0:
        return "без детей"
    if kids:
        return f"{n} {'ребёнок' if n == 1 else 'детей' if n >= 5 else 'ребёнка'}"
    return f"{n} {'питомец' if n == 1 else 'питомцев' if n >= 5 else 'питомца'}"


async def houses_screen(owner: int, in_chat: bool = False) -> tuple[str, list]:
    w = await store.wallet(owner)
    lines = ["🏠 <b>Дома</b>", "<i>👶 дети · 🐾 питомцы · 📈 к доходу. Новый заменяет старый, "
             f"при продаже минус {100 - catalog.SELL_SHARE}%</i>", ""]
    buttons = []
    for key in catalog.HOUSE_SALE:
        h = catalog.HOUSES[key]
        parts = [f"👶 {h['kids']}", f"🐾 {h['pets']}"]
        try:   # 🚘 места в гараже от дома
            from bot.cars import catalog as cars_cat
            from bot.cars import logic as cars
            if await cars.allowed(owner):
                parts.append(f"🅿️ {cars_cat.BASE_SLOTS + cars_cat.HOUSE_SLOTS.get(key, 0)}")
        except ImportError:
            pass
        if h["bonus"]:
            parts.append(f"📈 +{h['bonus']}%")
        lines.append(f"{h['emoji']} <b>{h['name']}</b> · {catalog.short_money(h['price'])}\n     " + " · ".join(parts))
        mine = w["house"] and catalog.HOUSE_ORDER.index(w["house"]) >= catalog.HOUSE_ORDER.index(key)
        if not mine:
            buttons.append((f"{h['emoji']} {h['name']}", _cb(owner, "hb", key)))
    if w["house"]:
        h = catalog.HOUSES[w["house"]]
        lines += ["", f"У тебя: {h['emoji']} <b>{h['name']}</b>"]
    lines += [f"На руках: {catalog.money(w['coins'])}"]
    rows = [buttons[i:i + 2] for i in range(0, len(buttons), 2)]
    rows.append(([("💸 Продать", _cb(owner, "hs"))] if w["house"] else []) + [_back(owner, in_chat)])
    return "\n".join(lines), rows


async def pets_screen(owner: int, in_chat: bool = False) -> tuple[str, list]:
    w = await store.wallet(owner)
    house = catalog.HOUSES.get(w["house"])
    animals = await store.animals_of(owner)
    lines = ["🐾 <b>Питомцы</b>", "<i>У каждого своё имя, кормить не надо. Кошке и собаке нужна квартира или больше</i>",
             ""]
    tier = house["tier"] if house else 0
    buttons = []
    for key in catalog.LIFE_PET_ORDER:
        p = catalog.LIFE_PETS[key]
        ok = tier >= p["tier"]
        lines.append(f"{p['emoji']} {p['name']} · <b>{catalog.short_money(p['price'])}</b>" + ("" if ok else " 🔒"))
        if ok:
            buttons.append((f"{p['emoji']} {p['name']}", _cb(owner, "pb", key)))
    if not house:
        lines += ["", "🏠 Сначала нужен дом"]
    else:
        lines += ["", f"<b>Твои:</b> {len(animals)} из {house['pets']}", *pets_lines(animals)]
    rows = [buttons[i:i + 2] for i in range(0, len(buttons), 2)]
    if not house:
        rows.append([("🏠 Дома", _cb(owner, "houses"))])
    rows.append(([("💸 Продать", _cb(owner, "ps"))] if animals else []) + [_back(owner, in_chat)])
    return "\n".join(lines), rows


async def kids_screen(owner: int, name: str, chat_id: int, in_chat: bool) -> tuple[str, list]:
    fam = await life.family(owner, chat_id, name)
    lines = ["👶 <b>Дети</b>", ""]
    rows = []
    if not fam.spouse:
        lines.append("Дети только в браке: /marry ответом на сообщение в чате")
    elif not fam.house:
        lines.append("Детям нужен дом. Купи его в 🏠 Дома")
        rows.append([("🏠 Дома", _cb(owner, "houses"))])
    else:
        lines.append(f"<b>Места:</b> {len(fam.kids)} из {fam.kids_max}" if len(fam.kids) <= fam.kids_max
                     else f"<b>Детей:</b> {len(fam.kids)}, больше {fam.kids_max} уже нельзя")
        lines += [esc(life.kid_line(k)) for k in fam.kids]
        birth = await store.birth_pair(owner, fam.spouse["user_id"])
        if birth:
            left = max(0, birth["due"] - time.time())
            lines += ["", f"🤰 Ждёте пополнение: ещё {int(left // 3600)} ч {int(left % 3600 // 60)} мин"]
            price = life.speedup_price(await store.wallet(owner))
            rows.append([(f"⚡ Ускорить · {catalog.short_money(price)}", _cb(0, "sp"))])
        elif len(fam.kids) < fam.kids_max:
            lines += ["", "🍼 Хотите ребёнка? Напиши в чате /baby, вторая половинка подтвердит"]
        unnamed = next((k for k in fam.kids if not k["name"]), None)
        if unnamed:
            rows.append([("✍️ Дать имя", _cb(0, "nm", unnamed["id"]))])
    rows.append([("⬅️ Назад", _cb(owner, "home"))])
    return "\n".join(lines), rows


def pets_lines(animals) -> list[str]:
    """Питомцы по видам, а не каждый отдельной строкой: «🦜 Попугай ×2», «🐕 Собака ×2: Килька»."""
    groups: dict[str, list] = {}
    for a in animals:
        groups.setdefault(a["species"], []).append(a["name"] or "")
    out = []
    for species, names in groups.items():
        info = catalog.LIFE_PETS.get(species, {"emoji": "🐾", "name": "Питомец"})
        line = f"{info['emoji']} {info['name']}" + (f" ×{len(names)}" if len(names) > 1 else "")
        named = [esc(n) for n in names if n]
        out.append(line + (": " + ", ".join(named) if named else ""))
    return out


async def family_text(user_id: int, name: str = "", chat_id: int = 0) -> str:
    """Карточка семьи (шаблон life_family): подписи жирные, каждый пункт своей строкой, питомцы по видам."""
    from bot.handlers.economy.common import clean_name
    w = await store.wallet(user_id, name)
    who = esc(clean_name(w["name"] or name))
    fam = await life.family(user_id, chat_id, name)
    if fam.spouse:
        marriage = (f"💍 <b>Брак:</b> {mention(fam.spouse['user_id'], clean_name(fam.spouse['name']))}\n"
                    f"⏳ <b>Вместе:</b> {life.days_since(fam.since)} дн.")
    else:
        marriage = "💍 <b>Брак:</b> не в браке"
    if fam.house:
        h = fam.house
        house = f"🏠 <b>Дом:</b> {h['emoji']} {h['name']}" + (f", +{h['bonus']}% к доходу" if h["bonus"] else "")
    else:
        house = "🏠 <b>Дом:</b> пока нет"
    kids = f"👶 <b>Дети:</b> {len(fam.kids)}" + (f" из {fam.kids_max}" if fam.house and len(fam.kids) <= fam.kids_max
                                                 else "")
    kids += "".join(f"\n{esc(life.kid_line(k))}" for k in fam.kids)
    if fam.spouse and await store.birth_pair(user_id, fam.spouse["user_id"]):
        kids += "\n🤰 Ждём пополнение"
    animals = f"🐾 <b>Питомцы:</b> {len(fam.animals)}" + (f" из {fam.pets_max}" if fam.house else "")
    animals += "".join(f"\n{line}" for line in pets_lines(fam.animals))
    return await texts.render("life_family", кто=who, брак=marriage, дом=house, дети=kids, животные=animals)


# ---------- команды в чате ----------

@router.message(F.chat.type.in_(GROUPS), F.text, life_filter)
async def on_life(message: Message, bot: Bot, lifecmd: str, chat_row) -> None:
    chat_id, user = message.chat.id, message.from_user
    try:
        if lifecmd == "shop":
            await _shop_link(bot, chat_id, message)
        elif lifecmd == "family":
            rt = message.reply_to_message
            target = rt.from_user if rt and rt.from_user and not rt.from_user.is_bot and not rt.forum_topic_created \
                else user
            if target.id != user.id:   # чужая семья: только карточка, кнопки у хозяина
                return await say(bot, chat_id, await family_text(target.id, name_of(target), chat_id), reply_to=message)
            text, rows = await home_screen(user.id, name_of(user), True, chat_id)
            await say(bot, chat_id, text, reply_to=message, markup=kb(rows))
        elif lifecmd == "house":
            await _house_card(bot, message)
        elif lifecmd == "pets":
            await _pets_card(bot, message)
        elif lifecmd == "baby":
            await _baby(bot, message)
        elif lifecmd == "name":
            await _name_cmd(bot, message)
        elif lifecmd == "marry":
            await _marry(bot, message)
        elif lifecmd == "divorce":
            fam = await life.family(user.id, chat_id, name_of(user))
            if not fam.spouse:
                return await say(bot, chat_id, "Ты не в браке", reply_to=message)
            await say(bot, chat_id, f"💔 {mention(user.id, name_of(user))} подаёт на развод с {_gen(fam.spouse)}\n"
                                    "Брак и дети пары будут стёрты. Дома и питомцы останутся у хозяев",
                      reply_to=message, markup=kb([[("💔 Да, развод", _cb(user.id, "dv")),
                                                    ("Передумать", _cb(user.id, "x"))]]))
    except Exception:
        log.exception("Жизнь: команда %s в чате %s", lifecmd, chat_id)


async def _pets_card(bot: Bot, message: Message) -> None:
    """🐾 В чате: только свои питомцы (ответом: чужие). Купить: кнопка в личку, в чате покупок нет."""
    rt = message.reply_to_message
    who = rt.from_user if rt and rt.from_user and not rt.from_user.is_bot and not rt.forum_topic_created \
        else message.from_user
    uid, name = who.id, name_of(who)
    animals = await store.animals_of(uid)
    me = await bot.me()
    mine = uid == message.from_user.id
    btn = kb([[("🐾 Купить питомца", f"https://t.me/{me.username}?start=pets", "success")]]) if mine else None
    if not animals:
        return await say(bot, message.chat.id, f"🐾 {mention(uid, name)} пока без питомцев", reply_to=message, markup=btn)
    await say(bot, message.chat.id, f"🐾 <b>Питомцы</b> · {mention(uid, name)}\n\n" + "\n".join(pets_lines(animals)),
              reply_to=message, markup=btn)


async def _house_card(bot: Bot, message: Message) -> None:
    """🏠 В чате: свой дом со стикером (ответом: дом того человека). Нет дома: кнопка купить в личке."""
    rt = message.reply_to_message
    who = rt.from_user if rt and rt.from_user and not rt.from_user.is_bot and not rt.forum_topic_created \
        else message.from_user
    uid, name, chat_id = who.id, name_of(who), message.chat.id
    me = await bot.me()
    buy = kb([[("🏠 Купить дом", f"https://t.me/{me.username}?start=houses", "success")]])
    w = await store.wallet(uid, name)
    h = catalog.HOUSES.get(w["house"])
    if not h:
        return await say(bot, chat_id, f"🏠 {mention(uid, name)} пока без дома\nДом даёт места детям и питомцам, "
                                       "а большой ещё и прибавку к доходу",
                         reply_to=message, markup=buy if uid == message.from_user.id else None)
    sticker, own = await _house_sticker(w["house"]), False
    try:   # 💎 свой дом: своё название и стикер
        from bot.cars import own as own_mod
        view = await own_mod.house_view(uid, w["house"])
        if view and view["own"]:
            h, sticker, own = view, view["sticker"], True
    except ImportError:
        pass
    if sticker:
        from bot.services.out import reply_params
        try:
            await bot.send_sticker(chat_id, sticker, message_thread_id=thread_of(message),
                                   reply_parameters=reply_params(message))
        except Exception as exc:
            log.info("Дом: стикер не отправился: %s", exc)
    fam = await life.family(uid, chat_id, name)
    lines = [f"{h['emoji']} <b>{esc(h['name'])}</b> · {mention(uid, name)}"] + (["✨ Эксклюзив, один такой"] if own else [])
    lines += [f"👶 Дети: {len(fam.kids)} из {h['kids']}", f"🐾 Питомцы: {len(fam.animals)} из {h['pets']}"]
    try:   # 🚘 места в гараже (когда машины включены)
        from bot.cars import logic as cars
        from bot.cars import store as cars_store
        if await cars.allowed(uid):
            lines.append(f"🅿️ Гараж: {cars.parked(await cars_store.garage(uid))} из {cars.slots_for(w['house'])}")
    except ImportError:
        pass
    if h["bonus"]:
        lines.append(f"📈 +{h['bonus']}% к доходу")
    better = [k for k in catalog.HOUSE_SALE if catalog.HOUSE_ORDER.index(k) > catalog.HOUSE_ORDER.index(w["house"])]
    await say(bot, chat_id, "\n".join(lines), reply_to=message,
              markup=kb([[("🏠 Дом побольше", f"https://t.me/{me.username}?start=houses")]])
              if better and not own and uid == message.from_user.id else None)


async def _shop_link(bot: Bot, chat_id: int, message: Message | None = None) -> None:
    me = await bot.me()
    await say(bot, chat_id, "🛒 Магазин в личке бота: ник, стикер, дома, питомцы и монеты", reply_to=message,
              markup=kb([[("🛒 Открыть магазин", f"https://t.me/{me.username}?start=shop", "success")]]))


async def _marry(bot: Bot, message: Message) -> None:
    chat_id, user = message.chat.id, message.from_user
    rt = message.reply_to_message
    target = rt.from_user if rt and rt.from_user and not rt.from_user.is_bot and not rt.forum_topic_created else None
    if not target:
        return await say(bot, chat_id, "Напиши /marry ответом на сообщение того, кому делаешь предложение",
                         reply_to=message)
    o = await life.propose_marry(chat_id, user.id, name_of(user), target.id, name_of(target))
    if isinstance(o, str):
        return await say(bot, chat_id, o, reply_to=message)
    text = await texts.render("life_propose", кто=mention(user.id, name_of(user)),
                              кому=mention(target.id, name_of(target)), цена=catalog.money(catalog.WEDDING_PRICE))
    await say(bot, chat_id, text, reply_to=message,
              markup=kb([[("💍 Да", _cb(target.id, "my", o.id), "success"), ("💔 Нет", _cb(target.id, "mn", o.id))]]))


async def _name_cmd(bot: Bot, message: Message) -> None:
    """/name Айя: имя последнему ребёнку пары без имени (если пропустили кнопку)."""
    chat_id, user = message.chat.id, message.from_user
    name = life.clean_name(_arg(message.text))
    if not name:
        return await say(bot, chat_id, "Имя до 20 символов, без ссылок, @ и мата: /name Айя", reply_to=message)
    m = await store.marriage_main(user.id, chat_id)
    k = await store.unnamed_kid_pair(user.id, m["spouse"]) if m else None
    if not k:
        return await say(bot, chat_id, "Ребёнка без имени нет", reply_to=message)
    await store.name_kid(k["id"], name)
    await say(bot, chat_id, await texts.render("life_baby_named", эмодзи="👦" if k["gender"] == "m" else "👧",
                                               имя=esc(name), кто=mention(user.id, name_of(user))), reply_to=message)


async def _baby(bot: Bot, message: Message) -> None:
    chat_id, user = message.chat.id, message.from_user
    o = await life.propose_baby(chat_id, user.id, name_of(user))
    if isinstance(o, str):
        return await say(bot, chat_id, o, reply_to=message)
    text = await texts.render("life_baby_ask", кто=mention(user.id, name_of(user)), кому=mention(o.b, o.b_name))
    await say(bot, chat_id, text, reply_to=message,
              markup=kb([[("✅ Да, хотим", _cb(o.b, "by", o.id), "success"), ("Не сейчас", _cb(o.b, "bn", o.id))]]))


# ---------- имена ответом на сообщение бота ----------

def _pending_for(message: Message) -> tuple | None:
    rt = message.reply_to_message
    key = (message.chat.id, rt.message_id) if rt else None
    if key is None and message.chat.type == "private":
        key = next((k for k, v in PENDING.items() if k[0] == message.chat.id), None)
    item = PENDING.get(key) if key else None
    if not item or time.time() > item[3] or message.from_user.id not in item[2]:
        return None
    return key, item


async def name_filter(message: Message) -> dict | bool:
    if not message.from_user or not message.text or message.text.startswith("/") or not PENDING:
        return False
    found = _pending_for(message)
    return {"pending": found} if found else False


@router.message(F.text, name_filter)
async def on_name(message: Message, bot: Bot, pending: tuple) -> None:
    key, (kind, ref, _, _) = pending
    name = life.clean_name(message.text)
    if not name:
        return await say(bot, message.chat.id, "Имя до 20 символов, без ссылок, @ и мата. Попробуй ещё раз",
                         reply_to=message)
    PENDING.pop(key, None)
    user = message.from_user
    if kind == "kid":
        k = await store.kid(ref)
        if not k:
            return
        await store.name_kid(ref, name)
        text = await texts.render("life_baby_named", эмодзи="👦" if k["gender"] == "m" else "👧", имя=esc(name),
                                  кто=mention(user.id, name_of(user)))
    else:
        a = await store.animal(ref)
        if not a:
            return
        await store.name_animal(ref, name)
        info = catalog.LIFE_PETS[a["species"]]
        text = await texts.render("life_animal", эмодзи=info["emoji"], кто=mention(user.id, name_of(user)),
                                  вид=info["name"].lower(), имя=esc(name))
    await say(bot, message.chat.id, text, reply_to=message)


def _wait_name(sent: Message, kind: str, ref: int, who: tuple[int, ...]) -> None:
    for k, v in list(PENDING.items()):
        if time.time() > v[3]:
            PENDING.pop(k, None)
    PENDING[(sent.chat.id, sent.message_id)] = (kind, ref, who, time.time() + catalog.NAME_TTL)


# ---------- тост и шутка от нейросети (только в чате; не вышло: шутка из базы) ----------

async def _ai_line(chat_id: int, task: str) -> str:
    from bot import ai, prompts
    from bot.services import talk
    chat = await db.get_chat(chat_id)
    if not chat:
        return ""
    try:
        system, _ = await talk.context(chat)
        answer = await ai.chat([{"role": "system", "content": system}, {"role": "user", "content": task}],
                               max_tokens=120, kind="life")
    except Exception:
        return ""
    return prompts.clean_reply(answer or "", chat["bot_name"], limit=300)


# ---------- кнопки ----------

@router.callback_query(F.data.startswith("lf:"))
async def on_button(cb: CallbackQuery, bot: Bot) -> None:
    parts = cb.data.split(":")
    owner, action = int(parts[1]), parts[2]
    arg = parts[3] if len(parts) > 3 else ""
    user = cb.from_user
    in_chat = cb.message is not None and cb.message.chat.type in GROUPS
    if in_chat:
        chat = await db.get_chat(cb.message.chat.id)
        if not hooks.enabled(chat):
            return await cb.answer("Жизнь в этом чате выключена", show_alert=True)
    if action in ("sp", "nm"):   # ускорить и дать имя: любой из двоих родителей
        return await _parents_button(cb, bot, action, arg)
    if user.id != owner:
        return await cb.answer(NOT_YOURS if action not in ("my", "mn", "by", "bn") else "Это решать не тебе",
                               show_alert=True)
    try:
        await _button(cb, bot, user, action, arg, in_chat)
    except Exception:
        log.exception("Жизнь: кнопка %s", cb.data)
        await cb.answer("что-то пошло не так, попробуй ещё раз", show_alert=True)


async def _edit(cb: CallbackQuery, text: str, rows: list | None = None) -> None:
    await cb.answer()
    markup = kb(rows) if rows else None
    try:
        await cb.message.edit_text(text, parse_mode="HTML", reply_markup=markup, disable_web_page_preview=True)
    except Exception:
        await cb.message.answer(text, parse_mode="HTML", reply_markup=markup)


_STK: dict[int, tuple[int, int]] = {}   # стикер дома над карточкой покупки (чат, сообщение), убираем при переходе


async def _drop_sticker(bot: Bot, uid: int) -> None:
    got = _STK.pop(uid, None)
    if got:
        try:
            await bot.delete_message(*got)
        except Exception:
            pass


async def _house_sticker(key: str) -> str:
    try:   # 🖼 стикеры домов ставит владелец в админке (bot/cars)
        from bot.cars import store as cars_store
        return (await cars_store.house_stickers()).get(key, "")
    except ImportError:
        return ""


async def _button(cb: CallbackQuery, bot: Bot, user: User, action: str, arg: str, in_chat: bool) -> None:
    uid, name, chat_id = user.id, name_of(user), cb.message.chat.id
    if in_chat and action in ("hb", "hk", "hs", "hz", "pb", "pk", "ps", "pz"):   # покупки и продажи только в личке
        return await cb.answer("🛒 Покупки в личке бота: /shop", show_alert=True)
    if action != "hk":   # купил: стикер остаётся над покупкой
        await _drop_sticker(bot, uid)
    if action == "x":
        await cb.answer()
        try:
            await cb.message.delete()
        except Exception:
            await cb.message.edit_reply_markup(reply_markup=None)
    elif action == "home":
        _ORIGIN.pop(uid, None)
        await _edit(cb, *await home_screen(uid, name, in_chat, chat_id if in_chat else 0))
    elif action == "fam":
        await _edit(cb, await family_text(uid, name, chat_id if in_chat else 0), [[("⬅️ Назад", _cb(uid, "home"))]])
    elif action == "shop":
        await cb.answer()
        await _shop_link(bot, chat_id)
    elif action == "kids":
        await _edit(cb, *await kids_screen(uid, name, chat_id if in_chat else 0, in_chat))
    elif action == "houses":
        if in_chat:   # покупка домов в личке, в чате только ссылка
            await cb.answer()
            me = await bot.me()
            return await say(bot, chat_id, "🏠 Дома покупаются в личке бота", markup=kb([[
                ("🏠 Открыть дома", f"https://t.me/{me.username}?start=houses", "success")]]))
        if arg == "s":
            _ORIGIN[uid] = "s"
        await _edit(cb, *await houses_screen(uid, in_chat))
    elif action == "hb":
        h = catalog.HOUSES[arg]
        w = await store.wallet(uid)
        back = catalog.sell_price(w["house_price"]) if w["house"] else 0
        note = f"\nСтарый дом продастся с минусом {100 - catalog.SELL_SHARE}%, вернётся {catalog.money(back)}" if back else ""
        text = (f"{h['emoji']} <b>{h['name']}</b> за <b>{catalog.money(h['price'])}</b>?\n"
                f"{_places(h['kids'], True)}, {_places(h['pets'], False)}{note}\n"
                f"У тебя: {catalog.money(w['coins'])}")
        rows = [[("✅ Купить", _cb(uid, "hk", arg), "success"), ("⬅️ Назад", _cb(uid, "houses"))]]
        sticker = await _house_sticker(arg)
        if sticker:   # как выглядит дом: стикер над карточкой, карточку шлём заново под ним
            try:
                await cb.answer()
                s = await bot.send_sticker(chat_id, sticker, message_thread_id=cb.message.message_thread_id
                                           if cb.message.is_topic_message else None)
                _STK[uid] = (chat_id, s.message_id)
                await cb.message.delete()
                return await cb.message.answer(text, parse_mode="HTML", reply_markup=kb(rows))
            except Exception as exc:
                log.info("Дома: стикер не отправился: %s", exc)
        await _edit(cb, text, rows)
    elif action == "hk":
        res = await life.buy_house(uid, arg)
        if isinstance(res, str):
            return await cb.answer(res, show_alert=True)
        _STK.pop(uid, None)
        h = catalog.HOUSES[arg]
        await _edit(cb, *await houses_screen(uid, in_chat))
        await say(bot, chat_id, await texts.render("life_house", эмодзи=h["emoji"], кто=mention(uid, name),
                                                   дом=h["name"]))
    elif action == "hs":
        w = await store.wallet(uid)
        if not w["house"]:
            return await cb.answer("У тебя нет своего дома", show_alert=True)
        h = catalog.HOUSES[w["house"]]
        await _edit(cb, f"Продать {h['emoji']} <b>{h['name']}</b> за "
                        f"<b>{catalog.money(catalog.sell_price(w['house_price']))}</b>?\n"
                        f"Это цена покупки минус {100 - catalog.SELL_SHARE}%",
                    [[("💸 Продать", _cb(uid, "hz")), ("⬅️ Назад", _cb(uid, "houses"))]])
    elif action == "hz":
        res = await life.sell_house(uid)
        if isinstance(res, str):
            return await cb.answer(res, show_alert=True)
        await cb.answer(f"Продано, +{catalog.money(res)}", show_alert=True)
        await _edit(cb, *await houses_screen(uid, in_chat))
    elif action == "pets":
        if in_chat:   # покупка питомцев в личке, в чате только ссылка
            await cb.answer()
            me = await bot.me()
            return await say(bot, chat_id, "🐾 Питомцы покупаются в личке бота", markup=kb([[
                ("🐾 Открыть питомцев", f"https://t.me/{me.username}?start=pets", "success")]]))
        if arg == "s":
            _ORIGIN[uid] = "s"
        await _edit(cb, *await pets_screen(uid, in_chat))
    elif action == "pb":
        p = catalog.LIFE_PETS[arg]
        await _edit(cb, f"{p['emoji']} {p['name']} за <b>{catalog.money(p['price'])}</b>?\nПокупаем?",
                    [[("✅ Купить", _cb(uid, "pk", arg), "success"), ("⬅️ Назад", _cb(uid, "pets"))]])
    elif action == "pk":
        res = await life.buy_animal(uid, arg)
        if isinstance(res, str):
            return await cb.answer(res, show_alert=True)
        p = catalog.LIFE_PETS[arg]
        await _edit(cb, *await pets_screen(uid, in_chat))
        how = "Напиши имя ответом на это сообщение" if in_chat else "Напиши имя"
        whom = p["name"].lower()
        whom = whom[:-1] + "у" if whom.endswith("а") else whom
        sent = await say(bot, chat_id, f"{p['emoji']} {mention(uid, name)} заводит {whom}! Как назовёшь? {how}",
                         thread=thread_of(cb.message) if in_chat else None)
        _wait_name(sent, "animal", res, (uid,))
    elif action == "ps":
        mine = await store.animals_of(uid)
        rows = [[(f"💸 {life.animal_line(a)} · {catalog.num(catalog.sell_price(a['price']))}", _cb(uid, "pz", a["id"]))]
                for a in mine]
        await _edit(cb, f"Кого продаём? Цена покупки минус {100 - catalog.SELL_SHARE}%, деньги сразу",
                    rows + [[("⬅️ Назад", _cb(uid, "pets"))]])
    elif action == "pz":
        res = await life.sell_animal(uid, int(arg))
        if isinstance(res, str):
            return await cb.answer(res, show_alert=True)
        await cb.answer(f"Продано, +{catalog.money(res)}", show_alert=True)
        await _edit(cb, *await pets_screen(uid, in_chat))
    elif action in ("my", "mn"):
        o = life.offer(int(arg))
        if not o:
            return await cb.answer("Предложение уже неактуально", show_alert=True)
        if action == "mn":
            life.OFFERS.pop(o.id, None)
            return await _edit(cb, f"💔 {mention(o.b, o.b_name)} отказывает {mention(o.a, o.a_name)}. Бывает")
        why = await life.accept_marry(o, uid)
        if why:
            return await cb.answer(why, show_alert=True)
        text = await texts.render("life_wedding", первый=mention(o.a, o.a_name), второй=mention(o.b, o.b_name))
        await _edit(cb, text)
        if in_chat:
            from bot import prompts
            toast = await _ai_line(chat_id, prompts.wedding_task(o.a_name, o.b_name))
            if toast:
                await say(bot, chat_id, f"🥂 {esc(toast)}")
    elif action in ("by", "bn"):
        o = life.offer(int(arg))
        if not o:
            return await cb.answer("Вопрос уже неактуален", show_alert=True)
        if action == "bn":
            life.OFFERS.pop(o.id, None)
            return await _edit(cb, f"🍼 {mention(o.b, o.b_name)} говорит: давай попозже")
        res = await life.accept_baby(o, uid, thread_of(cb.message) or 0)
        if isinstance(res, str):
            return await cb.answer(res, show_alert=True)
        price = life.speedup_price(await store.wallet(o.a))
        await _edit(cb, await texts.render("life_baby_wait", кто=f"{mention(o.a, o.a_name)} и {mention(o.b, o.b_name)}",
                                           часов=catalog.BABY_HOURS),
                    [[(f"⚡ Ускорить · {catalog.num(price)} 💵", _cb(0, "sp"))]])
    elif action == "dv":
        res = await life.divorce(chat_id, uid)
        if isinstance(res, str):
            return await cb.answer(res, show_alert=True)
        gone = []
        left = (f"{', '.join(gone[:-1])} и {gone[-1]}" if len(gone) > 1 else gone[0]) if gone else ""
        left = f"{esc(left)} {'уехали' if len(gone) > 1 else 'уехал(а)'} к бабушке" if left else ""
        left = left[:1].upper() + left[1:]
        text = await texts.render("life_divorce", первый=mention(uid, name),
                                  второй=mention(res["spouse_id"], res["spouse_name"]), кто_уехал=left)
        joke = ""
        if in_chat:
            from bot import prompts
            joke = await _ai_line(chat_id, prompts.divorce_task(name, res["spouse_name"], res["days"], ", ".join(gone)))
        joke = esc(joke) if joke else random.choice(DIVORCE_JOKES).replace("{дней}", str(res["days"]))
        await _edit(cb, f"{text}\n\n💬 {joke}")
    else:
        await cb.answer()


async def _parents_button(cb: CallbackQuery, bot: Bot, action: str, arg: str) -> None:
    """⚡ Ускорить рождение и ✍️ Дать имя: жмёт любой из двоих в браке этого чата."""
    chat_id, uid = cb.message.chat.id, cb.from_user.id
    if action == "sp":
        res = await life.speed_up(chat_id, uid)
        if isinstance(res, str):
            return await cb.answer(res, show_alert=True)
        await cb.answer(f"⚡ Ускорено за {catalog.money(res)}. Совсем скоро!", show_alert=True)
        try:
            await cb.message.edit_reply_markup(reply_markup=None)
        except Exception:
            pass
        return await deliver_births(bot)
    k = await store.kid(int(arg)) if arg.isdigit() else None
    if not k or uid not in (k["parent1"], k["parent2"]):
        return await cb.answer("Имя дают родители", show_alert=True)
    if k["name"]:
        return await cb.answer(f"Уже есть имя: {k['name']}", show_alert=True)
    await cb.answer()
    sent = await say(bot, chat_id, f"✍️ {mention(uid, name_of(cb.from_user))}, напиши имя ответом на это сообщение",
                     thread=thread_of(cb.message))
    _wait_name(sent, "kid", k["id"], (k["parent1"], k["parent2"]))


async def deliver_births(bot: Bot) -> None:
    """Раз в минуту (и сразу после ускорения): кто родился, о том пишем в чат брака с кнопкой «Дать имя»."""
    for chat_id, p1, p2, kid_id, gender, thread in await life.born_now():
        try:
            a, b = await store.wallet(p1), await store.wallet(p2)
            text = await texts.render("life_baby_born", кто=f"{mention(p1, a['name'])} и {mention(p2, b['name'])}",
                                      пол="👦 мальчик" if gender == "m" else "👧 девочка")
            await say(bot, chat_id, text, thread=thread or None,
                      markup=kb([[("✍️ Дать имя", _cb(0, "nm", kid_id), "success")]]))
        except Exception as exc:
            log.info("Рождение в %s не отправилось: %s", chat_id, exc)
