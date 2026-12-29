"""🏦 Банк в чате и в личке (логика: bot/economy/bank.py).

Короткие команды (суммы: 500к, 1кк, 1,5млн, всё):
  банк, /bank          карточка банка с кнопками
  сейф, /safe          сейф: положить и снять кнопками
  сейф 500к, /save     положить в сейф (не грабят)
  снять 500к, /take    снять из сейфа
  мини 100к            вклад ⚡ Мини: +3% каждые 6 ч
  сутки 1кк            вклад 🏛 Сутки: +15% за 24 ч
  макси 2кк            вклад 💎 Макси: +45% за 3 дня
  забрать, /collect    проценты и созревшие вклады
  кредит, /loan        меню кредита: взять и погасить кнопками
Старые длинные (в банк 500к, вклад надёжный 1кк, кредит 500к, вернуть кредит, погасить) тоже работают.
Кнопки bk:<хозяин>:<действие>[:<что>]: в чате жмёт только хозяин. Сумму после кнопки пишут ответом на сообщение бота
(в личке просто текстом), «отмена» отменяет."""

import logging
import re
import time
from datetime import datetime

from aiogram import Bot, F, Router
from aiogram.types import CallbackQuery, Message

from bot import config
from bot.economy import bank, catalog, hooks, store
from bot.economy.bets import parse_amount
from bot.handlers.economy.common import clean_name, kb, name_of
from bot.middlewares import GROUPS
from bot.services.out import say
from bot.textutil import mention

log = logging.getLogger(__name__)
router = Router(name="economy_bank")

_TAIL = r"(?:@\w+)?\s*[!?.]*\s*$"
_AMT = r"(?P<amt>всё|все|\d[\d ]{0,15}(?:[.,]\d+)?\s*(?:кк|к|k|млн)?)"
COMMANDS = [
    ("home", re.compile(r"^\s*(?:банк|мой банк|/bank)" + _TAIL, re.I)),
    ("safe", re.compile(r"^\s*(?:сейф|мой сейф|хранение|/safe)" + _TAIL, re.I)),
    ("put", re.compile(r"^\s*(?:сейф|в сейф|в банк|/save(?:@\w+)?)\s+" + _AMT + r"\s*$", re.I)),
    ("take", re.compile(r"^\s*(?:снять|из сейфа|из банка|/take(?:@\w+)?)\s+" + _AMT + r"\s*$", re.I)),
    ("dep", re.compile(r"^\s*(?:вклад\s+)?(?P<kind>мини|сутки|макси|быстрый|надёжный|надежный|золотой)\s+" + _AMT
                       + r"\s*$", re.I)),
    ("collect", re.compile(r"^\s*(?:забрать|забрать вклад|забрать вклады|/collect)" + _TAIL, re.I)),
    ("loanmenu", re.compile(r"^\s*(?:кредит|мой кредит|/loan)" + _TAIL, re.I)),
    ("loan", re.compile(r"^\s*(?:кредит|/loan(?:@\w+)?)\s+" + _AMT + r"\s*$", re.I)),
    ("repay", re.compile(r"^\s*(?:погасить|вернуть кредит|/repay(?:@\w+)?)(?:\s+" + _AMT + r")?\s*$", re.I)),
]
NOT_YOURS = "Это не твой банк, открой свой: банк"
ASK = "✏️ Сумма {how}: 500к, 1кк или всё\nОтмена: отмена"
PENDING: dict[tuple[int, int], tuple[int, str, str, float]] = {}   # (чат, сообщение) → (кто, что, вклад, до когда)


def match(text: str) -> tuple[str, dict] | None:
    for name, rx in COMMANDS:
        m = rx.match(text or "")
        if m:
            return name, m.groupdict()
    return None


def _amount(raw: str | None) -> int | None | str:
    """None: всё. Число. '' если не разобрали."""
    if raw is None:
        return None
    if raw.strip().lower() in ("всё", "все"):
        return None
    n = parse_amount(raw)
    return n if n and n > 0 else ""


def _cb(owner: int, action: str, arg: str = "") -> str:
    return f"bk:{owner}:{action}" + (f":{arg}" if arg else "")


def _left(sec: float) -> str:
    sec = int(sec)
    d, h, m = sec // 86400, sec % 86400 // 3600, sec % 3600 // 60
    if d:
        return f"{d} дн. {h} ч"
    if h:
        return f"{h} ч {m} мин"
    return f"{max(1, m)} мин"


def _m(n: int) -> str:
    return catalog.money(n)


# ---------- экраны ----------

async def home_screen(uid: int, name: str, in_chat: bool) -> tuple[str, list]:
    w = await store.wallet(uid)
    deps = await bank.deposits(uid)
    ln = await bank.loan(uid)
    lines = [f"🏦 <b>Банк</b> · {clean_name(name)}", "",
             f"👛 <b>На руках:</b> {_m(w['coins'])}", f"🔒 <b>В сейфе:</b> {_m(await bank.stored(uid))}", ""]
    ready = 0
    if deps:
        lines.append("📈 <b>Вклады</b>")
        for kind in bank.KINDS:
            row = deps.get(kind)
            if not row:
                continue
            emoji, title = bank.KINDS[kind]
            st = bank.dep_state(row)
            lines.append(f"{emoji} {title}: <b>{_m(row['amount'])}</b>")
            if st["ready"]:
                ready += st["profit"] + (0 if kind == "fast" else row["amount"])
                lines.append(f"✅ можно забрать +{_m(st['profit'])}")
            else:
                lines.append(f"⏳ через {_left(st['left'])} · +{_m(st['profit'])}")
    else:
        lines.append("📈 <b>Вклады:</b> нет")
    lines.append("")
    if not ln:
        lines.append("💳 <b>Кредит:</b> нет")
    elif time.time() > ln["due"]:
        lines.append(f"⛔ <b>Кредит просрочен:</b> долг {_m(ln['debt'])}")
    else:
        lines.append(f"💳 <b>Кредит:</b> вернуть {_m(ln['debt'])} · ⏳ {_left(ln['due'] - time.time())}")
    lines += ["", "<i>🔒 Деньги в банке не ограбят</i>"]
    if in_chat:
        lines.append("<i>сейф 500к · снять 500к · сутки 1кк · забрать</i>")
    rows = [[(f"💸 Забрать {catalog.short_money(ready)}", _cb(uid, "collect"), "success")]] if ready else []
    rows += [[("🔒 Сейф", _cb(uid, "store")), ("📈 Вклады", _cb(uid, "deps"))],
             [("💳 Кредит", _cb(uid, "loan")), ("🏆 Топ банка", _cb(uid, "top"))],
             [("✖️ Закрыть", _cb(uid, "x"))] if in_chat else [("⬅️ Профиль", "pf:home")]]
    return "\n".join(lines), rows


async def _who(uid: int) -> str:
    return clean_name((await store.wallet(uid))["name"])


async def store_screen(uid: int) -> tuple[str, list]:
    w = await store.wallet(uid)
    text = (f"🔒 <b>Сейф</b> · {await _who(uid)}\n\nДеньги лежат в банке, /rob их не достанет.\nПроцентов нет, снять можно в любой момент.\n\n"
            f"👛 <b>На руках:</b> {_m(w['coins'])}\n🔒 <b>В сейфе:</b> {_m(await bank.stored(uid))}\n\n"
            "<i>сейф 500к · снять 500к · сейф всё</i>")
    return text, [[("➕ Положить", _cb(uid, "ask", "put"), "success"), ("➖ Снять", _cb(uid, "ask", "take"))],
                  [("⬅️ Назад", _cb(uid, "home"))]]


async def deps_screen(uid: int) -> tuple[str, list]:
    deps = await bank.deposits(uid)
    limit = await bank.dep_limit(uid)
    used = sum(r["amount"] for r in deps.values())
    c = bank.CFG
    text = (f"📈 <b>Вклады</b> · {await _who(uid)}\n\n"
            f"⚡ <b>Мини</b> · +{c['fast_pct']}% каждые {c['fast_h']} ч\n<i>забирай сам, снять когда угодно</i>\n\n"
            f"🏛 <b>Сутки</b> · +{c['safe_pct']}% за {c['safe_h']} ч\n<i>заморожен до срока</i>\n\n"
            f"💎 <b>Макси</b> · +{c['gold_pct']}% за {c['gold_h'] // 24} дня\n<i>заморожен до срока</i>\n\n"
            "Раньше срока: без процентов\n"
            f"📊 <b>Лимит:</b> {'без предела' if limit is None else _m(limit)}"
            + (f", занято {catalog.short_money(used)}" if used else "")
            + "\n\n<i>мини 100к · сутки 1кк · макси 2кк · забрать</i>")
    def label(kind: str) -> str:
        emoji, title = bank.KINDS[kind]
        return f"{emoji} {title}" + (" ✅" if kind in deps else "")
    return text, [[(label("fast"), _cb(uid, "dep", "fast")), (label("safe"), _cb(uid, "dep", "safe"))],
                  [(label("gold"), _cb(uid, "dep", "gold")), ("💸 Забрать", _cb(uid, "collect"), "success")],
                  [("⬅️ Назад", _cb(uid, "home"))]]


async def dep_card(uid: int, kind: str) -> tuple[str, list]:
    row = (await bank.deposits(uid)).get(kind)
    emoji, title = bank.KINDS[kind]
    st = bank.dep_state(row)
    when = "✅ можно забрать" if st["ready"] else f"⏳ через {_left(st['left'])}"
    text = (f"{emoji} <b>{title}</b>\n\n💵 <b>Вклад:</b> {_m(row['amount'])}\n"
            f"📈 <b>Доход:</b> +{_m(st['profit'])}\n{when}")
    if st["ready"]:
        rows = [[("💸 Забрать", _cb(uid, "collect"), "success"), ("🔓 Закрыть", _cb(uid, "close", kind))]]
    else:
        text += "\n\n<i>Закрыть сейчас: без процентов</i>" if st["locked"] or kind != "fast" else ""
        rows = [[("🔓 Закрыть", _cb(uid, "close", kind))]]
    return text, rows + [[("⬅️ Вклады", _cb(uid, "deps"))]]


async def loan_screen(uid: int) -> tuple[str, list]:
    ln = await bank.loan(uid)
    c = bank.CFG
    if not ln:
        limit = await bank.loan_limit(uid)
        text = (f"💳 <b>Кредит</b> · {await _who(uid)}\n\n"
                f"💵 <b>Можно взять:</b> {'сколько нужно' if limit is None else 'до ' + _m(limit)}\n"
                f"📅 <b>Срок:</b> {c['loan_days']} дня\n💸 <b>Вернуть:</b> +{c['loan_pct']}% сверху\n\n"
                "⚠️ <b>Не вернул вовремя:</b>\nполовина заработка уходит в долг, ставки, кости, переводы и /rob "
                "закрыты, долг виден в профиле\n\n<i>Один кредит за раз. Лимит растёт с уровнем</i>")
        return text, [[("💳 Взять", _cb(uid, "ask", "loan"), "primary")], [("⬅️ Назад", _cb(uid, "home"))]]
    w = await store.wallet(uid)
    late = time.time() > ln["due"]
    text = (f"💳 <b>Кредит</b> · {await _who(uid)}" + (" ⛔ <b>просрочен</b>" if late else "") + "\n\n"
            f"💵 <b>Взял:</b> {_m(ln['taken'])}\n💸 <b>Вернуть:</b> {_m(ln['debt'])}\n"
            + (f"⏳ <b>Осталось:</b> {_left(ln['due'] - time.time())}\n" if not late else
               "⚠️ Половина заработка уходит в долг\n")
            + f"\n👛 На руках: {_m(w['coins'])}")
    return text, [[("✅ Вернуть всё", _cb(uid, "repay"), "success"), ("➖ Часть", _cb(uid, "ask", "repay"))],
                  [("⬅️ Назад", _cb(uid, "home"))]]


async def top_text(chat_id: int | None) -> str:
    rows = await bank.top(chat_id)
    title = "🏆 <b>Топ банка чата</b>" if chat_id else "🌍 <b>Топ банка всех чатов</b>"
    if not rows:
        return f"{title}\n\nПока в банке пусто. Положи: сейф 500к"
    medals = ["🥇", "🥈", "🥉"]
    lines = [title, ""]
    for i, r in enumerate(rows):
        place = medals[i] if i < 3 else f"{i + 1}."
        lines.append(f"{place} <b>{mention(r['user_id'], clean_name(r['name']))}</b> · {_m(r['total'])}")
    return "\n".join(lines) + "\n\n<i>Хранение и вклады вместе</i>"


def top_kb(owner: int, chat_id: int | None):
    return [[("💬 Этот чат", _cb(owner, "top"), "primary" if chat_id else ""),
             ("🌍 Все чаты", _cb(owner, "topg"), "" if chat_id else "primary")], [("⬅️ Назад", _cb(owner, "home"))]]


# ---------- действия (общие для команд и ввода суммы) ----------

async def do(uid: int, action: str, amount, kind: str = "", chat_id: int = 0) -> tuple[str, list | None]:
    """Выполнить и вернуть (текст ответа, кнопки)."""
    if action == "put":
        res = await bank.put(uid, amount)
        if isinstance(res, str):
            return res, None
        w = await store.wallet(uid)
        return (f"🔒 <b>+{_m(res)}</b> в сейф\n👛 {_m(w['coins'])} · 🔒 {_m(await bank.stored(uid))}"), None
    if action == "take":
        res = await bank.take(uid, amount)
        if isinstance(res, str):
            return res, None
        w = await store.wallet(uid)
        return (f"👛 <b>+{_m(res)}</b> из сейфа\n👛 {_m(w['coins'])} · 🔒 {_m(await bank.stored(uid))}"), None
    if action == "dep":
        if amount is None:
            amount = (await store.wallet(uid))["coins"]
        why = await bank.open_dep(uid, kind, amount)
        if why:
            return why, None
        emoji, title = bank.KINDS[kind]
        hours = bank.kind_hours(kind)
        when = f"каждые {hours} ч" if kind == "fast" else (f"через {hours} ч" if hours < 48 else f"через {hours // 24} дня")
        return (f"{emoji} <b>{title}:</b> {_m(amount)} → +{_m(amount * bank.kind_pct(kind) // 100)} {when}"), None
    if action == "loan":
        if amount is None:
            limit = await bank.loan_limit(uid)
            if limit is None:
                return "Напиши сумму кредита: 500к или 1кк", None
            amount = limit
        limit = await bank.loan_limit(uid)
        if limit is not None and amount > limit:
            return f"💳 Можно взять до {_m(limit)}\nЛимит растёт с уровнем", None
        if await bank.loan(uid):
            return "💳 Кредит уже есть. Сначала верни его", None
        days = bank.CFG["loan_days"]
        return (f"💳 <b>Взять кредит?</b>\n\n💵 Получишь: <b>{_m(amount)}</b>\n💸 Вернуть: <b>{_m(bank.to_pay(amount))}</b>\n"
                f"📅 Срок: {days} дня"), [[("✅ Беру", _cb(uid, "lyes", str(amount)), "success"),
                                           ("Отмена", _cb(uid, "home"))]]
    if action == "repay":
        res = await bank.repay(uid, amount)
        if isinstance(res, str):
            return res, None
        paid, left = res
        return (f"✅ Погасил <b>{_m(paid)}</b>\n" + ("💳 Кредит закрыт 🎉" if not left else f"💸 Осталось: {_m(left)}")), None
    if action == "collect":
        back, profit = await bank.collect(uid)
        if not back and not profit:
            return "⏳ Пока нечего забирать", None
        parts = ([f"💵 вклады {_m(back)}"] if back else []) + ([f"📈 проценты +{_m(profit)}"] if profit else [])
        return "💸 <b>Забрал</b> " + " · ".join(parts), None
    return "", None


# ---------- команды ----------

async def bank_filter(message: Message, chat_row=None) -> dict | bool:
    if not message.from_user or not message.text:
        return False
    if message.chat.type in GROUPS and not hooks.enabled(chat_row):
        return False
    found = match(message.text)
    if found and found[0] in ("put", "take", "dep", "loan", "repay") and found[1].get("amt"):
        n = _amount(found[1]["amt"])
        if n == "" or (n is not None and n < 1000):   # «сутки 2», «снять 5»: обычный разговор, не банк
            return False
    return {"bankcmd": found} if found else False


@router.message(F.text, bank_filter)
async def on_bank(message: Message, bot: Bot, bankcmd: tuple[str, dict]) -> None:
    action, g = bankcmd
    user, chat_id = message.from_user, message.chat.id
    in_chat = message.chat.type in GROUPS
    try:
        if action == "home":
            text, rows = await home_screen(user.id, name_of(user), in_chat)
            return await say(bot, chat_id, text, reply_to=message, markup=kb(rows))
        if action == "safe":   # 🔒 сейф: сразу экран сейфа
            text, rows = await store_screen(user.id)
            return await say(bot, chat_id, text, reply_to=message, markup=kb(rows))
        if action == "loanmenu":   # 💳 кредит: меню, взять и погасить кнопками
            text, rows = await loan_screen(user.id)
            return await say(bot, chat_id, text, reply_to=message, markup=kb(rows))
        if action == "collect" and not await bank.deposits(user.id):
            return   # «забрать» без вкладов: обычное слово в разговоре, молчим
        amount = _amount(g.get("amt")) if action != "collect" else None
        if amount == "":
            return await say(bot, chat_id, "Напиши сумму числом: 500к, 1кк или всё", reply_to=message)
        kind = bank.KIND_WORDS.get((g.get("kind") or "").lower(), "")
        text, rows = await do(user.id, action, amount, kind, chat_id)
        if text:
            await say(bot, chat_id, text, reply_to=message, markup=kb(rows) if rows else None)
    except Exception:
        log.exception("Банк: команда %s", action)


# ---------- сумма ответом на сообщение бота ----------

def _pending_for(message: Message):
    rt = message.reply_to_message
    key = (message.chat.id, rt.message_id) if rt else None
    if key is None and message.chat.type == "private":
        key = next((k for k in PENDING if k[0] == message.chat.id), None)
    item = PENDING.get(key) if key else None
    if not item or time.time() > item[3] or message.from_user.id != item[0]:
        return None
    return key, item


async def amount_filter(message: Message) -> dict | bool:
    if not PENDING or not message.from_user or not message.text or message.text.startswith("/"):
        return False
    found = _pending_for(message)
    return {"bankwait": found} if found else False


@router.message(F.text, amount_filter)
async def on_amount(message: Message, bot: Bot, bankwait: tuple) -> None:
    key, (uid, action, kind, _) = bankwait
    if message.text.strip().lower() in ("отмена", "стоп", "cancel"):
        PENDING.pop(key, None)
        return await say(bot, message.chat.id, "Отменил", reply_to=message)
    amount = _amount(message.text)
    if amount == "":
        return await say(bot, message.chat.id, "Напиши сумму числом: 500к, 1кк или всё", reply_to=message)
    PENDING.pop(key, None)
    text, rows = await do(uid, action, amount, kind, message.chat.id)
    if text:
        await say(bot, message.chat.id, text, reply_to=message, markup=kb(rows) if rows else None)


# ---------- кнопки ----------

async def _edit(cb: CallbackQuery, text: str, rows: list | None = None) -> None:
    try:
        await cb.answer()
    except Exception:
        pass
    markup = kb(rows) if rows else None
    try:
        await cb.message.edit_text(text, parse_mode="HTML", reply_markup=markup)
    except Exception as exc:
        if "not modified" not in str(exc):
            await cb.message.answer(text, parse_mode="HTML", reply_markup=markup)


@router.callback_query(F.data.startswith("bk:"))
async def on_button(cb: CallbackQuery, bot: Bot) -> None:
    parts = cb.data.split(":")
    owner, action = int(parts[1]), parts[2]
    arg = parts[3] if len(parts) > 3 else ""
    user = cb.from_user
    in_chat = cb.message is not None and cb.message.chat.type in GROUPS
    if user.id != owner:
        return await cb.answer(NOT_YOURS, show_alert=True)
    if in_chat:
        from bot import db
        if not hooks.enabled(await db.get_chat(cb.message.chat.id)):
            return await cb.answer("Деньги в этом чате выключены", show_alert=True)
    uid, chat_id = user.id, cb.message.chat.id
    try:
        if action == "x":
            await cb.answer()
            try:
                await cb.message.delete()
            except Exception:
                await cb.message.edit_reply_markup(reply_markup=None)
        elif action == "home":
            await _edit(cb, *await home_screen(uid, name_of(user), in_chat))
        elif action == "store":
            await _edit(cb, *await store_screen(uid))
        elif action == "deps":
            await _edit(cb, *await deps_screen(uid))
        elif action == "dep":
            if arg in await bank.deposits(uid):
                return await _edit(cb, *await dep_card(uid, arg))
            await _ask(cb, bot, uid, "dep", arg, in_chat)
        elif action == "close":
            res = await bank.close_dep(uid, arg)
            if isinstance(res, str):
                return await cb.answer(res, show_alert=True)
            back, profit = res
            await cb.answer(f"Вернул {catalog.num(back)}" + (f" и +{catalog.num(profit)} процентов" if profit else
                                                              ", проценты сгорели"), show_alert=True)
            await _edit(cb, *await deps_screen(uid))
        elif action == "collect":
            text, _ = await do(uid, "collect", None)
            await cb.answer(re.sub(r"<[^>]+>", "", text)[:190], show_alert=True)
            await _edit(cb, *await home_screen(uid, name_of(user), in_chat))
        elif action == "loan":
            await _edit(cb, *await loan_screen(uid))
        elif action == "lyes":
            why = await bank.take_loan(uid, int(arg), chat_id if in_chat else 0)
            if why:
                return await cb.answer(why, show_alert=True)
            ln = await bank.loan(uid)
            due = datetime.fromtimestamp(ln["due"], config.TZ).strftime("%d.%m %H:%M")
            await _edit(cb, f"💳 <b>Кредит взят:</b> {_m(ln['taken'])}\n💸 Вернуть {_m(ln['debt'])} до {due}",
                        [[("⬅️ Банк", _cb(uid, "home"))]])
        elif action == "repay":
            text, _ = await do(uid, "repay", None)
            await cb.answer(re.sub(r"<[^>]+>", "", text)[:190], show_alert=True)
            await _edit(cb, *await loan_screen(uid))
        elif action in ("top", "topg"):
            scope = chat_id if action == "top" and in_chat else None
            await _edit(cb, await top_text(scope), top_kb(uid, scope) if in_chat else [[("⬅️ Назад", _cb(uid, "home"))]])
        elif action == "ask":
            await _ask(cb, bot, uid, arg, "", in_chat)
        else:
            await cb.answer()
    except Exception:
        log.exception("Банк: кнопка %s", cb.data)
        await cb.answer("Что-то пошло не так, попробуй ещё раз", show_alert=True)


async def _ask(cb: CallbackQuery, bot: Bot, uid: int, action: str, kind: str, in_chat: bool) -> None:
    """Попросить сумму: в чате ответом на сообщение бота, в личке просто текстом."""
    await cb.answer()
    what = {"put": "🔒 Сколько положить в сейф?", "take": "➖ Сколько снять из сейфа?",
            "loan": "💳 Сколько взять в кредит?", "repay": "➖ Сколько вернуть?"}.get(action)
    if action == "dep":
        emoji, title = bank.KINDS[kind]
        what = f"{emoji} Сколько положить на {title}?"
    how = "ответом на это сообщение" if in_chat else "сообщением"
    sent = await say(bot, cb.message.chat.id, f"{what}\n{ASK.format(how=how)}",
                     reply_to=cb.message if in_chat else None)
    for k, v in list(PENDING.items()):
        if time.time() > v[3] or v[0] == uid:
            PENDING.pop(k, None)
    PENDING[(cb.message.chat.id, sent.message_id)] = (uid, action, kind, time.time() + 600)
