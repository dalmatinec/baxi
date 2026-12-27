"""⚔️ Спор дня (команда и кнопки) и 💌 анонимная валентинка (в личке с ботом).

Валентинка: в личке «валентинка» или /valentine → выбрать чат → получатель (@username, ID или пересланное
сообщение; человек должен хоть раз писать в этом чате) → текст до 300 символов → проверка на оскорбления →
отправка. Получатель запускал бота: приходит ему в личку с кнопками 💌 Ответить анонимно, ⚠️ Пожаловаться,
🚫 Не получать. Не запускал: бот публикует в чате с упоминанием. Жалоба уходит владельцу вместе с отправителем.
Лимит: 3 валентинки в сутки от одного человека."""

import json
import logging
import re
import time

from aiogram import Bot, F, Router
from aiogram.types import CallbackQuery, InlineKeyboardButton, InlineKeyboardMarkup, Message

from bot import ai, config, db
from bot.services import perms, spor
from bot.textutil import esc, full_name, mention

log = logging.getLogger(__name__)
router = Router(name="extras")
GROUPS = {"group", "supergroup"}
DAY_LIMIT, MAX_LEN = 3, 300
SCHEMA = """
CREATE TABLE IF NOT EXISTS valentines (
    id INTEGER PRIMARY KEY AUTOINCREMENT, sender INTEGER NOT NULL, sender_name TEXT NOT NULL DEFAULT '',
    recipient INTEGER NOT NULL, recipient_name TEXT NOT NULL DEFAULT '', chat_id INTEGER NOT NULL,
    text TEXT NOT NULL, ts REAL NOT NULL, way TEXT NOT NULL DEFAULT '', replied INTEGER NOT NULL DEFAULT 0
);
"""
_ready = False
_val: dict[int, dict] = {}     # кто сейчас пишет валентинку или ответ


def kb(rows: list[list[tuple[str, str]]]) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text=t, callback_data=d) for t, d in row]
                                                 for row in rows if row])


async def _ensure() -> None:
    global _ready
    if not _ready:
        await db.conn().executescript(SCHEMA)
        await db.conn().commit()
        _ready = True


# ---------- ⚔️ спор дня ----------

def _spor_word(text: str) -> bool:
    t = re.sub(r"@\w+", "", (text or "").lower()).strip(" !?.")
    return t in ("спор дня", "/spor", "давай спор", "бакси спор дня", "бакси, спор дня")


async def spor_filter(message: Message, chat_row=None) -> bool:
    return bool(chat_row is not None and not config.LITE and chat_row["spor"] and not chat_row["free"]
                and _spor_word(message.text or ""))


@router.message(F.chat.type.in_(GROUPS), F.text, spor_filter)
async def on_spor(message: Message, bot: Bot, chat_row) -> None:
    thread = message.message_thread_id if message.is_topic_message else None
    err = await spor.start(bot, chat_row, manual=True, thread=thread)
    if err:
        await message.reply(err)


@router.callback_query(F.data.startswith("sp:v:"))
async def cb_spor_vote(cb: CallbackQuery, bot: Bot) -> None:
    _, _, sid, choice = cb.data.split(":")
    text, row = await spor.vote(int(sid), cb.from_user.id, int(choice))
    await cb.answer(text)
    if row is not None:
        await spor.refresh(bot, row)


@router.callback_query(F.data.startswith("sp:x:"))
async def cb_spor_end(cb: CallbackQuery, bot: Bot) -> None:
    sid = int(cb.data.split(":")[2])
    if cb.message is None or not await perms.is_real_admin_id(bot, cb.message.chat.id, cb.from_user.id):
        return await cb.answer("Завершить спор может админ чата", show_alert=True)
    ok = await spor.finish(bot, sid)
    await cb.answer("🏁 Спор завершён" if ok else "Уже завершён")


# ---------- 💌 валентинка ----------

async def _kv_list(key: str) -> set[int]:
    try:
        return set(json.loads(await db.kv_get(key) or "[]"))
    except ValueError:
        return set()


async def _kv_add(key: str, uid: int) -> None:
    items = await _kv_list(key)
    items.add(uid)
    await db.kv_set(key, json.dumps(sorted(items)))


def _is_val_word(text: str) -> bool:
    t = (text or "").lower().strip(" !?.")
    return t in ("валентинка", "/valentine", "отправить валентинку", "признание")


async def _chats_of(user_id: int) -> list:
    return await db.fetch_all("SELECT c.chat_id, c.title FROM users u JOIN chats c ON c.chat_id = u.chat_id "
                              "WHERE u.user_id = ? AND c.approved = 1 AND c.active = 1 AND u.msg_count > 0 "
                              "ORDER BY u.last_seen DESC LIMIT 8", (user_id,))


async def start_valentine(message_or_cb, user) -> None:
    await _ensure()
    target = message_or_cb.message if getattr(message_or_cb, "data", None) is not None else message_or_cb
    if user.id in await _kv_list("val_ban"):
        return await target.answer("💌 Отправка валентинок для тебя закрыта.")
    sent = await db.fetch_all("SELECT COUNT(*) AS n FROM valentines WHERE sender = ? AND ts > ?",
                              (user.id, time.time() - 86400))
    if sent and sent[0]["n"] >= DAY_LIMIT:
        return await target.answer(f"💌 На сегодня всё: не больше {DAY_LIMIT} валентинок в сутки. Приходи завтра.")
    chats = await _chats_of(user.id)
    if not chats:
        return await target.answer("💌 Валентинку можно отправить только в чат, где мы оба есть. Напиши хоть раз в "
                                   "таком чате, и он появится здесь.")
    _val[user.id] = {"step": "chat"}
    rows = [[(f"💬 {(c['title'] or 'чат')[:28]}", f"vl:c:{c['chat_id']}")] for c in chats]
    rows.append([("✖️ Отмена", "vl:x")])
    await target.answer("💌 <b>Анонимная валентинка</b>\n\nКто отправил, получатель не узнает. В каком чате этот "
                        "человек?", parse_mode="HTML", reply_markup=kb(rows))


@router.message(F.chat.type == "private", F.text.func(_is_val_word))
async def on_val_word(message: Message) -> None:
    await start_valentine(message, message.from_user)


@router.callback_query(F.data == "vl:new")
async def cb_val_new(cb: CallbackQuery) -> None:
    await cb.answer()
    await start_valentine(cb, cb.from_user)


@router.callback_query(F.data == "vl:x")
async def cb_val_cancel(cb: CallbackQuery) -> None:
    _val.pop(cb.from_user.id, None)
    await cb.answer("Отменено")
    try:
        await cb.message.edit_text("💌 Валентинка отменена.")
    except Exception:
        pass


@router.callback_query(F.data.startswith("vl:c:"))
async def cb_val_chat(cb: CallbackQuery) -> None:
    st = _val.get(cb.from_user.id)
    if not st:
        return await cb.answer("Начни заново: напиши валентинка")
    cid = int(cb.data.split(":")[2])
    if cid not in {c["chat_id"] for c in await _chats_of(cb.from_user.id)}:
        return await cb.answer("Этого чата нет в списке", show_alert=True)
    st.update(step="to", chat=cid)
    await cb.answer()
    await cb.message.edit_text("👤 <b>Кому?</b> Пришли @username, ID или перешли сюда любое его сообщение.\n"
                               "<i>Человек должен хоть раз писать в этом чате.</i>", parse_mode="HTML",
                               reply_markup=kb([[("✖️ Отмена", "vl:x")]]))


def _waiting(step: str):
    def check(message: Message) -> bool:
        st = _val.get(message.from_user.id) if message.from_user else None
        return message.chat.type == "private" and bool(st) and st.get("step") == step
    return check


@router.message(_waiting("to"))
async def on_val_to(message: Message) -> None:
    st = _val[message.from_user.id]
    cid = st["chat"]
    row = None
    origin = getattr(message, "forward_origin", None)
    if origin is not None:
        u = getattr(origin, "sender_user", None)
        if u is None:
            return await message.answer("У этого человека скрыта пересылка. Пришли его @username или ID.")
        row = await db.get_user(cid, u.id)
    else:
        t = (message.text or "").strip()
        if t.lstrip("-").isdigit():
            row = await db.get_user(cid, int(t))
        elif t.startswith("@") and len(t) > 2:
            found = await db.fetch_all("SELECT * FROM users WHERE chat_id = ? AND lower(username) = ?",
                                       (cid, t[1:].lower()))
            row = found[0] if found else None
        else:
            return await message.answer("Пришли @username, ID или перешли его сообщение.")
    if row is None:
        return await message.answer("Не нашёл такого человека в этом чате. Он должен хоть раз там писать.")
    if row["user_id"] == message.from_user.id:
        return await message.answer("Себе валентинку нельзя 😄 Пришли другого человека.")
    if row["user_id"] in await _kv_list("val_off"):
        _val.pop(message.from_user.id, None)
        return await message.answer("Этот человек не принимает валентинки.")
    st.update(step="text", to=row["user_id"], to_name=row["name"])
    await message.answer(f"✍️ Получатель: <b>{esc(row['name'])}</b>. Что написать? До {MAX_LEN} символов, "
                         "одним сообщением.",
                         parse_mode="HTML", reply_markup=kb([[("✖️ Отмена", "vl:x")]]))


BAD = re.compile(r"(сук|бля|хуй|хуе|пизд|ебан|ебат|гандон|шлюх|урод|дебил|мразь|тварь|убью|сдохни)", re.I)


async def _clean_ok(text: str) -> bool:
    """Без оскорблений, угроз и пошлости. Нейросеть проверяет, без неё проверка по словам."""
    if BAD.search(text):
        return False
    if not ai.enabled():
        return True
    data = await ai.chat_json_as("check", [{"role": "user", "content": (
        "Это анонимная валентинка или ответ на неё в Telegram. Можно: признание, комплимент, шутка, флирт без пошлости. "
        "Нельзя: оскорбления, угрозы, травля, сексуальный контент, национальные и религиозные оскорбления. "
        f'Ответь только JSON {{"ok": true}} или {{"ok": false}}.\n\nТекст: {text}')}], max_tokens=20, temperature=0)
    return not (isinstance(data, dict) and data.get("ok") is False)


@router.message(_waiting("text"), F.text)
async def on_val_text(message: Message) -> None:
    st = _val[message.from_user.id]
    text = message.text.strip()
    if len(text) > MAX_LEN:
        return await message.answer(f"Длинновато: {len(text)} символов, можно до {MAX_LEN}. Сократи и пришли ещё раз.")
    if not await _clean_ok(text):
        return await message.answer("🚫 Так не пойдёт: в валентинке не должно быть оскорблений, угроз и пошлости. "
                                    "Перепиши по-доброму.")
    st.update(step="confirm", text=text)
    await message.answer(f"💌 <b>Проверь</b>\n\nКому: <b>{esc(st['to_name'])}</b>\n\n{esc(text)}",
                         parse_mode="HTML", reply_markup=kb([[("💌 Отправить", "vl:send"), ("✖️ Отмена", "vl:x")]]))


def _card(text: str, title: str) -> str:
    return f"💌 <b>Тебе анонимная валентинка</b>\n<i>из чата {esc(title)}</i>\n\n{esc(text)}"


@router.callback_query(F.data == "vl:send")
async def cb_val_send(cb: CallbackQuery, bot: Bot) -> None:
    st = _val.pop(cb.from_user.id, None)
    if not st or st.get("step") != "confirm":
        return await cb.answer("Начни заново: напиши валентинка")
    await _ensure()
    u = cb.from_user
    chat = await db.get_chat(st["chat"])
    title = (chat["title"] if chat else "") or "чат"
    cur = await db.conn().execute("INSERT INTO valentines (sender, sender_name, recipient, recipient_name, chat_id, "
                                  "text, ts) VALUES (?, ?, ?, ?, ?, ?, ?)",
                                  (u.id, full_name(u.first_name, u.last_name, u.username), st["to"], st["to_name"],
                                   st["chat"], st["text"], time.time()))
    await db.conn().commit()
    vid = cur.lastrowid
    way = "dm"
    try:
        await bot.send_message(st["to"], _card(st["text"], title), parse_mode="HTML", reply_markup=kb([
            [("💌 Ответить анонимно", f"vl:r:{vid}"), ("⚠️ Пожаловаться", f"vl:w:{vid}")],
            [("🚫 Не получать валентинки", "vl:off")]]))
    except Exception:
        way = "chat"
        try:
            await bot.send_message(st["chat"], f"💌 {mention(st['to'], st['to_name'])}, тебе анонимная валентинка:\n\n"
                                               f"{esc(st['text'])}", parse_mode="HTML",
                                   reply_markup=kb([[("⚠️ Пожаловаться", f"vl:w:{vid}")]]))
        except Exception:
            way = "fail"
    await db.conn().execute("UPDATE valentines SET way = ? WHERE id = ?", (way, vid))
    await db.conn().commit()
    await cb.answer()
    done = {"dm": "✅ Доставлено в личку. Если ответит, ответ придёт сюда.",
            "chat": "✅ У человека закрыта личка с ботом, поэтому валентинка опубликована в чате, без твоего имени.",
            "fail": "😔 Не получилось доставить: бот не может написать ни в личку, ни в чат."}[way]
    await cb.message.edit_text(f"💌 {done}")


@router.callback_query(F.data.startswith("vl:r:"))
async def cb_val_reply(cb: CallbackQuery) -> None:
    await _ensure()
    vid = int(cb.data.split(":")[2])
    rows = await db.fetch_all("SELECT * FROM valentines WHERE id = ?", (vid,))
    if not rows or rows[0]["recipient"] != cb.from_user.id:
        return await cb.answer()
    if rows[0]["replied"]:
        return await cb.answer("Ответ на эту валентинку уже отправлен", show_alert=True)
    _val[cb.from_user.id] = {"step": "reply", "vid": vid}
    await cb.answer()
    await cb.message.answer(f"✍️ Напиши ответ одним сообщением, до {MAX_LEN} символов. Он уйдёт отправителю, имени "
                            "друг друга вы не узнаете.", reply_markup=kb([[("✖️ Отмена", "vl:x")]]))


@router.message(_waiting("reply"), F.text)
async def on_val_reply(message: Message, bot: Bot) -> None:
    st = _val[message.from_user.id]
    text = message.text.strip()
    if len(text) > MAX_LEN:
        return await message.answer(f"Длинновато, можно до {MAX_LEN} символов.")
    if not await _clean_ok(text):
        return await message.answer("🚫 Без оскорблений, угроз и пошлости, перепиши по-доброму.")
    _val.pop(message.from_user.id, None)
    row = (await db.fetch_all("SELECT * FROM valentines WHERE id = ?", (st["vid"],)))[0]
    await db.conn().execute("UPDATE valentines SET replied = 1 WHERE id = ?", (row["id"],))
    await db.conn().commit()
    try:
        await bot.send_message(row["sender"], f"💌 <b>Ответ на твою валентинку</b> (получатель: {esc(row['recipient_name'])}):\n\n"
                                              f"{esc(text)}", parse_mode="HTML")
        await message.answer("✅ Ответ отправлен анонимно.")
    except Exception:
        await message.answer("😔 Не получилось доставить ответ: отправитель закрыл личку с ботом.")


@router.callback_query(F.data.startswith("vl:w:"))
async def cb_val_complain(cb: CallbackQuery, bot: Bot) -> None:
    await _ensure()
    vid = int(cb.data.split(":")[2])
    rows = await db.fetch_all("SELECT * FROM valentines WHERE id = ?", (vid,))
    if not rows or rows[0]["recipient"] != cb.from_user.id:
        return await cb.answer("Пожаловаться может только получатель", show_alert=True)
    r = rows[0]
    chat = await db.get_chat(r["chat_id"])
    await cb.answer("⚠️ Жалоба отправлена, разберёмся", show_alert=True)
    text = (f"⚠️ <b>Жалоба на валентинку</b>\n\nОт: {mention(r['sender'], r['sender_name'])} "
            f"(<code>{r['sender']}</code>)\nКому: {mention(r['recipient'], r['recipient_name'])}\n"
            f"Чат: {esc((chat['title'] if chat else '') or str(r['chat_id']))}\n\n{esc(r['text'])}")
    for owner in config.OWNER_IDS:
        try:
            await bot.send_message(owner, text, parse_mode="HTML", reply_markup=kb([
                [("🚫 Запрет валентинок", f"vl:ban:{r['sender']}")]]))
        except Exception:
            pass


@router.callback_query(F.data.startswith("vl:ban:"))
async def cb_val_ban(cb: CallbackQuery) -> None:
    if cb.from_user.id not in config.OWNER_IDS:
        return await cb.answer()
    await _kv_add("val_ban", int(cb.data.split(":")[2]))
    await cb.answer("🚫 Больше не сможет отправлять валентинки", show_alert=True)


@router.callback_query(F.data == "vl:off")
async def cb_val_off(cb: CallbackQuery) -> None:
    await _kv_add("val_off", cb.from_user.id)
    await cb.answer("🚫 Валентинки тебе больше не придут", show_alert=True)


# ---------- 🎁 рефералы ----------

_ref_wait: set[int] = set()


async def ref_screen(user_id: int, bot: Bot, came: str = "p") -> tuple[str, InlineKeyboardMarkup]:
    """came: p из профиля, s из главного меню /start (Назад вернёт туда)."""
    from bot.services import referral, texts
    from bot.services.adorders import REF_SHARE
    me = await bot.me()
    w = await referral.wallet(user_id)
    text = await texts.render("ref_screen", процент=round(REF_SHARE * 100),
                              ссылка=f"<code>{referral.link(me.username or '', user_id)}</code>",
                              пришли=w["invited"], платят=w["paying"], баланс=f"{w['balance']:g}",
                              заработано=f"{w['earned']:g}", минимум=referral.MIN_OUT)
    from urllib.parse import quote
    share = ("https://t.me/share/url?url=" + quote(referral.link(me.username or "", user_id))
             + "&text=" + quote("Бакси: живой бот для чата с играми и модерацией 🤖"))
    kb_ = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="📤 Поделиться", url=share, style="success"),
         InlineKeyboardButton(text="💸 Вывести", callback_data="rf:out")],
        [InlineKeyboardButton(text="⬅️ Назад", callback_data="sc:start" if came == "s" else "pf:home")]])
    return text, kb_


@router.callback_query(F.data.startswith("rf:menu"))
async def cb_ref(cb: CallbackQuery, bot: Bot) -> None:
    """rf:menu:p из профиля, rf:menu:s из главного меню."""
    came = cb.data.split(":")[2] if cb.data.count(":") >= 2 else "p"
    text, markup = await ref_screen(cb.from_user.id, bot, came)
    await cb.answer()
    if cb.message.text:
        try:
            return await cb.message.edit_text(text, parse_mode="HTML", reply_markup=markup)
        except Exception:
            pass
    await cb.message.answer(text, parse_mode="HTML", reply_markup=markup)


@router.callback_query(F.data == "rf:out")
async def cb_ref_out(cb: CallbackQuery) -> None:
    from bot.services import referral
    w = await referral.wallet(cb.from_user.id)
    if w["balance"] < referral.MIN_OUT:
        return await cb.answer(f"Вывести можно от {referral.MIN_OUT}$, у тебя {w['balance']:g}$", show_alert=True)
    _ref_wait.add(cb.from_user.id)
    await cb.answer()
    await cb.message.answer(f"💸 Пришли адрес кошелька USDT (TON или TRC20) одним сообщением. Выведу "
                            f"<b>{w['balance']:g}$</b>.", parse_mode="HTML", reply_markup=kb([[("✖️ Отмена", "rf:x")]]))


@router.callback_query(F.data == "rf:x")
async def cb_ref_cancel(cb: CallbackQuery) -> None:
    _ref_wait.discard(cb.from_user.id)
    await cb.answer("Отменено")


@router.message(F.chat.type == "private", F.text, F.from_user.id.func(lambda uid: uid in _ref_wait))
async def on_ref_wallet(message: Message, bot: Bot) -> None:
    from bot.services import referral
    _ref_wait.discard(message.from_user.id)
    ok, text = await referral.request_payout(bot, message.from_user, message.text.strip())
    await message.answer(("✅ " if ok else "😔 ") + text)


@router.callback_query(F.data.startswith("rf:paid:"))
async def cb_ref_paid(cb: CallbackQuery, bot: Bot) -> None:
    if cb.from_user.id not in config.OWNER_IDS:
        return await cb.answer()
    from bot.services import referral
    text = await referral.mark_paid(bot, int(cb.data.split(":")[2]))
    await cb.answer(text, show_alert=True)
    try:
        await cb.message.edit_reply_markup(reply_markup=None)
    except Exception:
        pass


# ---------- 📜 правила чата: /rules или слово правила ----------

_rules_seen: dict[int, float] = {}


async def rules_filter(message: Message, chat_row=None) -> bool:
    if chat_row is None or chat_row["free"] or not (chat_row["rules_text"] or "").strip():   # 💳 правила по подписке
        return False
    t = re.sub(r"@\w+", "", (message.text or "").lower()).strip(" !?.")
    return t in ("/rules", "правила", "правила чата")


@router.message(F.chat.type.in_(GROUPS), F.text, rules_filter)
async def on_rules(message: Message, chat_row) -> None:
    from bot.textutil import typed_tags
    if time.time() - _rules_seen.get(message.chat.id, 0) < 30:
        return   # не чаще раза в 30 секунд на чат
    _rules_seen[message.chat.id] = time.time()
    await message.reply("📜 <b>Правила чата</b>\n\n" + typed_tags(chat_row["rules_text"]), parse_mode="HTML")
