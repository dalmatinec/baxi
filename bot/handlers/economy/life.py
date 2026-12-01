"""Жизнь: свадьба, дети, развод и семья в чате; магазин домов и животных только в личке.

В чате: /marry (ответом), /baby, /family (ответом: чужая), /divorce. /shop или «магазин» в чате дают кнопку в личку.
В личке: /shop или /profile → 🏠 Жизнь. Кнопки lf:<хозяин>:<действие>[:<что>]: в чате нажимает только тот,
кто открыл меню, остальным «это не твоё меню». Имена детям и животным пишут ответом на сообщение бота
(в личке можно просто текстом). Логика: bot/economy/life.py, цифры: catalog.py, тексты: services/texts.py."""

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
    ("baby", re.compile(r"^\s*(/baby)" + _TAIL, re.I)),
    ("family", re.compile(r"^\s*(/family|моя семья|семья)" + _TAIL, re.I)),
    ("divorce", re.compile(r"^\s*(/divorce)" + _TAIL, re.I)),
    ("shop", re.compile(r"^\s*(/shop|магазин|/life)" + _TAIL, re.I)),
]

# имя ждём ответом на это сообщение: (чат, сообщение) → (что, id, кто может назвать, до когда)
PENDING: dict[tuple[int, int], tuple[str, int, tuple[int, ...], float]] = {}
NOT_YOURS = "это не твоё меню, открой своё: /shop"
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

async def gender_screen(owner: int) -> tuple[str, list]:
    return ("👤 <b>Добро пожаловать в Жизнь!</b>\nСначала скажи, кто ты. Это нужно для слов «женат» и «замужем»",
            [[("👨 Мужчина", _cb(owner, "g", "m")), ("👩 Женщина", _cb(owner, "g", "f"))]])


async def home_screen(owner: int, name: str, in_chat: bool) -> tuple[str, list]:
    w = await store.wallet(owner, name)
    if not w["gender"]:
        return await gender_screen(owner)
    title = f"🛒 <b>Магазин</b> · {esc(name)}: {catalog.money(w['coins'])}" if in_chat else \
        f"🏠 <b>Жизнь</b> · {catalog.money(w['coins'])}"
    fam = await life.family(owner, name)
    lines = [title, "", *family_lines(fam)]
    rows = [[("🏠 Дома", _cb(owner, "houses")), ("🐾 Животные", _cb(owner, "pets"))],
            [("👨‍👩‍👧 Семья", _cb(owner, "fam"))]]
    rows.append([("✖️ Закрыть", _cb(owner, "x"))] if in_chat else [("⬅️ Профиль", "pf:home")])
    return "\n".join(lines), rows


def family_lines(fam: life.Family) -> list[str]:
    lines = []
    if fam.spouse:
        days = max(1, int((time.time() - fam.me["married_at"]) / 86400) + 1)
        lines.append(f"💍 {life.married_word(fam.me['gender'], esc(fam.spouse['name']))} · {days} дн.")
    else:
        lines.append("💍 Не в браке · /marry ответом на сообщение")
    lines.append(f"🏠 {fam.house['emoji']} {fam.house['name']}" if fam.house else "🏠 Без дома")
    if fam.kids:
        lines.append(" · ".join(esc(life.kid_line(k)) for k in fam.kids))
    if fam.animals:
        lines.append(" · ".join(esc(life.animal_line(a)) for a in fam.animals))
    return lines


async def houses_screen(owner: int) -> tuple[str, list]:
    w = await store.wallet(owner)
    lines = ["🏠 <b>Недвижимость</b>", "<i>Без дома нет детей и животных. Новый дом заменяет старый, "
             f"старый продаётся за {catalog.SELL_SHARE}%</i>", ""]
    rows, buttons = [], []
    for key in catalog.HOUSE_ORDER:
        h = catalog.HOUSES[key]
        extra = f", +{h['bonus']}% к доходу" if h["bonus"] else ""
        lines.append(f"{h['emoji']} <b>{h['name']}</b> · {catalog.money(h['price'])}\n"
                     f"   до {h['kids']} {'ребёнка' if h['kids'] == 1 else 'детей'}, "
                     f"до {h['pets']} {'животного' if h['pets'] == 1 else 'животных'}{extra}")
        mine = w["house"] and catalog.HOUSE_ORDER.index(w["house"]) >= catalog.HOUSE_ORDER.index(key)
        if not mine:
            buttons.append((f"{h['emoji']} {h['name']}", _cb(owner, "hb", key)))
    if w["house"]:
        h = catalog.HOUSES[w["house"]]
        lines += ["", f"У тебя: {h['emoji']} <b>{h['name']}</b>"]
    rows += [buttons[i:i + 2] for i in range(0, len(buttons), 2)]
    if w["house"]:
        rows.append([(f"💸 Продать за {catalog.SELL_SHARE}%", _cb(owner, "hs"))])
    rows.append([("⬅️ Назад", _cb(owner, "home"))])
    return "\n".join(lines), rows


async def pets_screen(owner: int) -> tuple[str, list]:
    fam = await life.family(owner)
    lines = ["🐾 <b>Животные</b>", "<i>У каждого своё имя, кормить не надо. Какие можно, зависит от дома</i>", ""]
    tier = fam.house["tier"] if fam.house else 0
    buttons = []
    for key in catalog.LIFE_PET_ORDER:
        p = catalog.LIFE_PETS[key]
        ok = tier >= p["tier"]
        lines.append(f"{p['emoji']} {p['name']} · {catalog.money(p['price'])}" + ("" if ok else " 🔒"))
        if ok:
            buttons.append((f"{p['emoji']} {p['name']}", _cb(owner, "pb", key)))
    if not fam.house:
        lines += ["", "Сначала нужен дом: 🏠 Дома"]
    else:
        lines += ["", f"Место в доме: {len(fam.animals)} из {fam.pets_max}"]
    mine = [a for a in fam.animals if a["owner_id"] == owner]
    rows = [buttons[i:i + 2] for i in range(0, len(buttons), 2)]
    if mine:
        rows.append([(f"💸 Продать за {catalog.SELL_SHARE}%", _cb(owner, "ps"))])
    rows.append([("⬅️ Назад", _cb(owner, "home"))])
    return "\n".join(lines), rows


async def family_text(user_id: int, name: str = "") -> str:
    fam = await life.family(user_id, name)
    who = esc(fam.me["name"] or name)
    if fam.spouse:
        days = max(1, int((time.time() - fam.me["married_at"]) / 86400) + 1)
        marriage = f"{life.married_word(fam.me['gender'], esc(fam.spouse['name']))} · {days} дн."
    else:
        marriage = "не в браке"
    house = f"{fam.house['emoji']} {fam.house['name']}" if fam.house else "без дома"
    kids = "\n".join(esc(life.kid_line(k)) for k in fam.kids) or "детей пока нет"
    animals = "\n".join(esc(life.animal_line(a)) for a in fam.animals) or "животных пока нет"
    return await texts.render("life_family", кто=who, брак=marriage, дом=house, дети=kids, животные=animals)


# ---------- команды в чате ----------

@router.message(F.chat.type.in_(GROUPS), F.text, life_filter)
async def on_life(message: Message, bot: Bot, lifecmd: str, chat_row) -> None:
    chat_id, user = message.chat.id, message.from_user
    try:
        if lifecmd == "shop":
            me = await bot.me()
            await say(bot, chat_id, "🛒 Магазин домов и животных в личке бота, у каждого свой",
                      reply_to=message, markup=kb([[("🛒 Открыть магазин", f"https://t.me/{me.username}?start=shop",
                                                     "success")]]))
        elif lifecmd == "family":
            rt = message.reply_to_message
            target = rt.from_user if rt and rt.from_user and not rt.from_user.is_bot and not rt.forum_topic_created \
                else user
            await say(bot, chat_id, await family_text(target.id, name_of(target)), reply_to=message)
        elif lifecmd == "marry":
            await _marry(bot, message)
        elif lifecmd == "baby":
            await _baby(bot, message)
        elif lifecmd == "divorce":
            fam = await _family_of(user)
            if not fam.spouse:
                return await say(bot, chat_id, "ты не в браке", reply_to=message)
            await say(bot, chat_id, f"💔 {mention(user.id, name_of(user))} подаёт на развод с {_gen(fam.spouse)}\n"
                                    "При разводе стирается всё: брак, дети и животные. Дома остаются тем, кто их купил",
                      reply_to=message, markup=kb([[("💔 Да, развод", _cb(user.id, "dv")),
                                                    ("Передумал(а)", _cb(user.id, "x"))]]))
    except Exception:
        log.exception("Жизнь: команда %s в чате %s", lifecmd, chat_id)


async def _family_of(user: User) -> life.Family:
    return await life.family(user.id, name_of(user))


async def _marry(bot: Bot, message: Message) -> None:
    chat_id, user = message.chat.id, message.from_user
    rt = message.reply_to_message
    target = rt.from_user if rt and rt.from_user and not rt.from_user.is_bot and not rt.forum_topic_created else None
    if not target:
        return await say(bot, chat_id, "напиши /marry ответом на сообщение того, кому делаешь предложение",
                         reply_to=message)
    o = await life.propose_marry(user.id, name_of(user), target.id, name_of(target))
    if isinstance(o, str):
        return await say(bot, chat_id, o, reply_to=message)
    text = await texts.render("life_propose", кто=mention(user.id, name_of(user)),
                              кому=mention(target.id, name_of(target)), цена=catalog.money(catalog.WEDDING_PRICE))
    await say(bot, chat_id, text, reply_to=message,
              markup=kb([[("💍 Да", _cb(target.id, "my", o.id), "success"), ("💔 Нет", _cb(target.id, "mn", o.id))]]))


async def _baby(bot: Bot, message: Message) -> None:
    chat_id, user = message.chat.id, message.from_user
    o = await life.propose_baby(user.id, name_of(user))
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
        return await say(bot, message.chat.id, "имя до 20 символов, без ссылок и @. Попробуй ещё раз",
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
    if user.id != owner:
        return await cb.answer(NOT_YOURS if action not in ("my", "mn", "by", "bn") else "это решать не тебе",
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


async def _button(cb: CallbackQuery, bot: Bot, user: User, action: str, arg: str, in_chat: bool) -> None:
    uid, name, chat_id = user.id, name_of(user), cb.message.chat.id
    if action == "x":
        await cb.answer()
        try:
            await cb.message.delete()
        except Exception:
            await cb.message.edit_reply_markup(reply_markup=None)
    elif action == "home":
        await _edit(cb, *await home_screen(uid, name, in_chat))
    elif action == "g":
        why = await life.set_gender(uid, arg)
        if why:
            return await cb.answer(why, show_alert=True)
        await _edit(cb, *await home_screen(uid, name, in_chat))
    elif action == "fam":
        await _edit(cb, await family_text(uid, name), [[("⬅️ Назад", _cb(uid, "home"))]])
    elif action == "houses":
        await _edit(cb, *await houses_screen(uid))
    elif action == "hb":
        h = catalog.HOUSES[arg]
        w = await store.wallet(uid)
        back = catalog.sell_price(w["house_price"]) if w["house"] else 0
        note = f"\nСтарый дом продастся, вернётся {catalog.money(back)}" if back else ""
        await _edit(cb, f"{h['emoji']} <b>{h['name']}</b> за <b>{catalog.money(h['price'])}</b>?{note}\n"
                        f"У тебя {catalog.money(w['coins'])}",
                    [[("✅ Купить", _cb(uid, "hk", arg), "success"), ("⬅️ Назад", _cb(uid, "houses"))]])
    elif action == "hk":
        res = await life.buy_house(uid, arg)
        if isinstance(res, str):
            return await cb.answer(res, show_alert=True)
        h = catalog.HOUSES[arg]
        await _edit(cb, *await houses_screen(uid))
        await say(bot, chat_id, await texts.render("life_house", эмодзи=h["emoji"], кто=mention(uid, name),
                                                   дом=h["name"]))
    elif action == "hs":
        w = await store.wallet(uid)
        if not w["house"]:
            return await cb.answer("у тебя нет своего дома", show_alert=True)
        h = catalog.HOUSES[w["house"]]
        await _edit(cb, f"Продать {h['emoji']} <b>{h['name']}</b> за "
                        f"<b>{catalog.money(catalog.sell_price(w['house_price']))}</b>?",
                    [[("💸 Продать", _cb(uid, "hz")), ("⬅️ Назад", _cb(uid, "houses"))]])
    elif action == "hz":
        res = await life.sell_house(uid)
        if isinstance(res, str):
            return await cb.answer(res, show_alert=True)
        await cb.answer(f"продано, +{catalog.money(res)}", show_alert=True)
        await _edit(cb, *await houses_screen(uid))
    elif action == "pets":
        await _edit(cb, *await pets_screen(uid))
    elif action == "pb":
        p = catalog.LIFE_PETS[arg]
        await _edit(cb, f"{p['emoji']} {p['name']} за <b>{catalog.money(p['price'])}</b>?\nПокупаем?",
                    [[("✅ Купить", _cb(uid, "pk", arg), "success"), ("⬅️ Назад", _cb(uid, "pets"))]])
    elif action == "pk":
        res = await life.buy_animal(uid, arg)
        if isinstance(res, str):
            return await cb.answer(res, show_alert=True)
        p = catalog.LIFE_PETS[arg]
        await _edit(cb, *await pets_screen(uid))
        how = "Напиши имя ответом на это сообщение" if in_chat else "Напиши имя"
        whom = p["name"].lower()
        whom = whom[:-1] + "у" if whom.endswith("а") else whom
        sent = await say(bot, chat_id, f"{p['emoji']} {mention(uid, name)} заводит {whom}! Как назовёшь? {how}",
                         thread=thread_of(cb.message) if in_chat else None)
        _wait_name(sent, "animal", res, (uid,))
    elif action == "ps":
        fam = await life.family(uid)
        mine = [a for a in fam.animals if a["owner_id"] == uid]
        rows = [[(f"💸 {life.animal_line(a)} · {catalog.num(catalog.sell_price(a['price']))}", _cb(uid, "pz", a["id"]))]
                for a in mine]
        await _edit(cb, "Кого продаём? Деньги вернутся сразу", rows + [[("⬅️ Назад", _cb(uid, "pets"))]])
    elif action == "pz":
        res = await life.sell_animal(uid, int(arg))
        if isinstance(res, str):
            return await cb.answer(res, show_alert=True)
        await cb.answer(f"продано, +{catalog.money(res)}", show_alert=True)
        await _edit(cb, *await pets_screen(uid))
    elif action in ("my", "mn"):
        o = life.offer(int(arg))
        if not o:
            return await cb.answer("предложение уже неактуально", show_alert=True)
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
            return await cb.answer("вопрос уже неактуален", show_alert=True)
        if action == "bn":
            life.OFFERS.pop(o.id, None)
            return await _edit(cb, f"🍼 {mention(o.b, o.b_name)} говорит: давай попозже")
        res = await life.accept_baby(o, uid)
        if isinstance(res, str):
            return await cb.answer(res, show_alert=True)
        kid_id, gender = res
        how = "Напишите имя ответом на это сообщение" if in_chat else "Напиши имя"
        text = await texts.render("life_baby_born", кто=f"{mention(o.a, o.a_name)} и {mention(o.b, o.b_name)}",
                                  пол="👦 мальчик" if gender == "m" else "👧 девочка")
        await _edit(cb, text.replace("Напишите имя ответом на это сообщение", how))
        _wait_name(cb.message, "kid", kid_id, (o.a, o.b))
    elif action == "dv":
        res = await life.divorce(uid)
        if isinstance(res, str):
            return await cb.answer(res, show_alert=True)
        gone = res["kids"] + res["animals"]
        left = (f"{', '.join(gone[:-1])} и {gone[-1]}" if len(gone) > 1 else gone[0]) if gone else ""
        left = f"{esc(left)} {'уехали' if len(gone) > 1 else 'уехал(а)'} к бабушке" if left else ""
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
