"""⌨️ Нижнее меню в личке (кнопки под полем ввода) и защита кнопок от спама.

  ITEMS, keyboard()   4 кнопки: Профиль, Заработать, Мои чаты, Поддержка. Меняются в /admin → Экраны и тексты →
                      ⌨️ Нижнее меню (название, цвет, премиум-эмодзи). Хранятся в kv bottom_menu.
  match()             нажатие внизу приходит обычным текстом: узнаём кнопку, в том числе по старому названию
  allow(), hold()     защита: одно действие за раз, повтор той же кнопки не чаще 0.5 с, больше 15 нажатий
                      за 10 с: 30 с тишины (владельца не глушим)
  track_requests      фильтр запросов к Telegram: запоминает последний экран в личке, чтобы нажатие внизу
                      открывало новый экран вместо старого (счета, заказы и оплату не трогаем); если Telegram
                      не принял премиум-эмодзи на кнопках, шлёт те же кнопки без них
Обработчик нажатий: bot/handlers/bottom.py, в группах нижнего меню нет никогда. В Нелли (LITE) его нет."""

import contextlib
import json
import time
from collections import deque

from aiogram.types import InlineKeyboardMarkup, KeyboardButton, Message, ReplyKeyboardMarkup

from bot import config, db

DEFAULT = [
    {"text": "👤 Профиль", "action": "pf:home", "style": "primary", "emoji": ""},
    {"text": "💸 Заработать", "action": "rf:menu:s", "style": "success", "emoji": ""},
    {"text": "⚙️ Мои чаты", "action": "act:mychats", "style": "", "emoji": ""},
    {"text": "💬 Поддержка", "action": "act:support", "style": "", "emoji": ""},
]
ACTION_NAMES = {"pf:home": "профиль", "rf:menu:s": "пригласить и заработать", "act:mychats": "мои чаты",
                "act:support": "поддержка"}
PLACEHOLDER = "Выбери в меню 👇"
ITEMS: list[dict] = []
OLD: dict[str, str] = {}   # прежние названия → действие: у кого старая клавиатура, кнопки всё равно работают


def enabled() -> bool:
    return not config.LITE


def _defaults() -> list[dict]:
    items = [dict(b) for b in DEFAULT]
    if not config.IS_MAIN:   # реферальная программа только у основного бота
        items = [b for b in items if b["action"] != "rf:menu:s"]
    return items


async def load() -> None:
    raw = await db.kv_get("bottom_menu")
    try:
        items = json.loads(raw) if raw else _defaults()
    except ValueError:
        items = _defaults()
    ITEMS[:] = [b for b in items if b.get("action") in ACTION_NAMES and (config.IS_MAIN or b["action"] != "rf:menu:s")]
    try:
        OLD.clear()
        OLD.update(json.loads(await db.kv_get("bottom_old") or "{}"))
    except ValueError:
        pass


async def save(items: list[dict]) -> None:
    """Сохранить кнопки; прежние названия запоминаем, чтобы старые клавиатуры у людей не сломались."""
    for b in ITEMS:
        new = next((x for x in items if x["action"] == b["action"]), None)
        if new and new["text"] != b["text"]:
            OLD[_norm(b["text"])] = b["action"]
    await db.kv_set("bottom_menu", json.dumps(items, ensure_ascii=False))
    await db.kv_set("bottom_old", json.dumps(OLD, ensure_ascii=False))
    ITEMS[:] = items


async def reset() -> None:
    await save(_defaults())
    await db.kv_set("bottom_menu", "")
    await load()


def _split(text: str) -> tuple[str, str]:
    """('👤', 'Профиль'): эмодзи в начале и остальное."""
    first, _, rest = (text or "").strip().partition(" ")
    if first and rest and not any(ch.isalnum() for ch in first):
        return first, rest.strip()
    return "", (text or "").strip()


def _norm(text: str) -> str:
    return " ".join((text or "").lower().split())


def icon_for(text: str, own: str = "") -> tuple[str, str]:
    """(id премиум-эмодзи, подпись): свой эмодзи кнопки или премиум-версия первого эмодзи из набора.
    С премиум-эмодзи обычный эмодзи из подписи убираем, чтобы не было двух подряд."""
    lead, rest = _split(text)
    if own:
        return own, rest if lead else text
    from bot.services import emoji
    ids = emoji.PACK.get(lead) if lead else None
    if ids:
        return ids[0], rest
    return "", text


def keyboard() -> ReplyKeyboardMarkup | None:
    if not enabled() or not ITEMS:
        return None
    buttons = []
    for b in ITEMS:
        icon, text = icon_for(b["text"], b.get("emoji", ""))
        kw = {"text": text}
        if icon:
            kw["icon_custom_emoji_id"] = icon
        if b.get("style") in ("primary", "success", "danger"):
            kw["style"] = b["style"]
        buttons.append(KeyboardButton(**kw))
    rows = [buttons[i:i + 2] for i in range(0, len(buttons), 2)]
    return ReplyKeyboardMarkup(keyboard=rows, resize_keyboard=True, is_persistent=True,
                               input_field_placeholder=PLACEHOLDER)


def match(text: str) -> dict | None:
    """Какая кнопка нижнего меню нажата: по полному названию, без эмодзи в начале или по старому названию."""
    if not enabled() or not text or len(text) > 64:
        return None
    t = _norm(text)
    for b in ITEMS:
        if t in (_norm(b["text"]), _norm(_split(b["text"])[1])):
            return b
    action = OLD.get(t) or next((a for old, a in OLD.items() if _norm(_split(old)[1]) == t), None)
    return next((b for b in ITEMS if b["action"] == action), None) if action else None


async def send_keyboard(bot, chat_id: int) -> None:
    """Поставить нижнее меню: отдельным коротким сообщением (у одного сообщения бывают либо инлайн-кнопки,
    либо нижнее меню). Прошлое такое сообщение убираем, чтобы в личке не копились."""
    markup = keyboard()
    if markup is None:
        return
    try:
        sent = await bot.send_message(chat_id, "⌨️ Меню всегда внизу", reply_markup=markup)
    except Exception:
        return
    old = await db.kv_get(f"bkm:{chat_id}")
    await db.kv_set(f"bkm:{chat_id}", str(sent.message_id))
    if old and old.isdigit():
        with contextlib.suppress(Exception):
            await bot.delete_message(chat_id, int(old))


# ---------- защита от спама кнопками ----------

DEBOUNCE, WINDOW, MAX_HITS, MUTE, BUSY_MAX = 0.35, 10.0, 15, 30.0, 20.0
_last: dict[int, tuple[str, float]] = {}
_hits: dict[int, deque] = {}
_muted: dict[int, float] = {}
_busy: dict[int, float] = {}


def allow(user_id: int, key: str) -> bool:
    """False: пропустить молча (тот же клик подряд, долбёжка, человек на паузе)."""
    now = time.monotonic()
    if len(_hits) > 20000:   # память не растёт бесконечно
        _hits.clear()
        _last.clear()
        _muted.clear()
    if user_id in config.OWNER_IDS:   # владелец быстро щёлкает настройки по кругу: только «одно действие за раз»
        return True
    if _muted.get(user_id, 0) > now:
        return False
    q = _hits.setdefault(user_id, deque())
    q.append(now)
    while q and now - q[0] > WINDOW:
        q.popleft()
    if len(q) > MAX_HITS:
        _muted[user_id] = now + MUTE
        q.clear()
        return False
    last = _last.get(user_id)
    _last[user_id] = (key, now)
    return not (last and last[0] == key and now - last[1] < DEBOUNCE)


def busy(user_id: int) -> bool:
    started = _busy.get(user_id)
    return started is not None and time.monotonic() - started < BUSY_MAX


@contextlib.asynccontextmanager
async def hold(user_id: int):
    """Пока бот выполняет действие человека, его новые нажатия пропускаем (зависшее отпускаем через 20 с)."""
    _busy[user_id] = time.monotonic()
    try:
        yield
    finally:
        _busy.pop(user_id, None)


# ---------- последний экран в личке ----------

SCREEN: dict[int, list[int]] = {}         # чат → сообщения последнего экрана (стикер профиля и сам экран)
_sticker: dict[int, tuple[int, float]] = {}


def _deletable(markup: InlineKeyboardMarkup) -> bool:
    """Счета, заказы и оплату не удаляем: человек мог как раз платить."""
    for row in markup.inline_keyboard:
        for b in row:
            if b.pay or (b.url and ("t.me/$" in b.url or "t.me/invoice" in b.url)):
                return False
            if b.callback_data and b.callback_data.startswith(("ord:", "pay", "st:buy", "pf:pcx")):
                return False
    return True


async def clear_screen(bot, chat_id: int) -> None:
    for mid in SCREEN.pop(chat_id, []):
        with contextlib.suppress(Exception):
            await bot.delete_message(chat_id, mid)


def _strip_icons(markup):
    rows = getattr(markup, "inline_keyboard", None) or getattr(markup, "keyboard", None)
    if not rows or not any(getattr(b, "icon_custom_emoji_id", None) for row in rows for b in row):
        return None
    new = [[b.model_copy(update={"icon_custom_emoji_id": None}) for b in row] for row in rows]
    field = "inline_keyboard" if getattr(markup, "inline_keyboard", None) else "keyboard"
    return markup.model_copy(update={field: new})


async def track_requests(make_request, bot, method):
    """Фильтр всех запросов: запоминаем экраны в личке; премиум-эмодзи на кнопках не прошли: шлём без них."""
    try:
        result = await make_request(bot, method)
    except Exception as exc:
        markup = getattr(method, "reply_markup", None)
        plain = _strip_icons(markup) if markup is not None and "emoji" in str(exc).lower() else None
        if plain is None:
            raise
        result = await make_request(bot, method.model_copy(update={"reply_markup": plain}))
    try:
        chat = getattr(method, "chat_id", None)
        if isinstance(chat, int) and chat > 0 and isinstance(result, Message):
            name = type(method).__name__
            if name == "SendSticker":
                _sticker[chat] = (result.message_id, time.monotonic())
            elif name in ("SendMessage", "SendPhoto", "SendAnimation", "SendVideo"):
                markup = getattr(method, "reply_markup", None)
                if isinstance(markup, InlineKeyboardMarkup):
                    if len(SCREEN) > 50000:
                        SCREEN.clear()
                    ids = []
                    st = _sticker.pop(chat, None)
                    if st and time.monotonic() - st[1] < 5:
                        ids.append(st[0])
                    SCREEN[chat] = ids + [result.message_id] if _deletable(markup) else []
    except Exception:
        pass
    return result
