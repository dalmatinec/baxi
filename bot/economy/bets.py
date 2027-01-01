"""Ставки на игры Telegram без самого Telegram: проверки, списание, расчёт выигрыша по выпавшему значению.

Слоты крутит сам бот. Остальные игры против Бакси: после ставки Бакси кидает первым (это и есть его бросок,
жмёшь на него и «Отправить», чтобы кинуть свой), потом кидает человек. У кого больше, тот выиграл: x1.8, ничья: ставка назад. В баскетболе и
футболе сравнивается попал или мимо. Считается только свежий бросок этого человека тем же эмодзи (не пересланный,
не через бота), в течение 30 секунд. Не кинул: ставка сгорает (иначе видели бросок Бакси и ждали возврата). Слоты без паузы и лимитов, у бросков не больше 6 в минуту.
Ставка списывается сразу, одним запросом, до броска. Лимиты: от 100 до 1 000 000, пауза 10 секунд,
не больше 6 ставок в минуту на человека. В среднем игрок получает назад около 90% ставок."""

import time
from collections import deque

from bot.economy import catalog, store

BET_MIN, BET_MAX = 100, 1_000_000
PAUSE, PER_MINUTE = 10, 6

# игра → эмодзи Telegram, название, как выигрывают
GAMES = {
    "slot": ("🎰", "Слоты", "777 x25 · три одинаковых x5 · две семёрки: ставка назад"),
    "cube": ("🎲", "Кубик", "Кидаешь ты, потом Бакси\nУ кого больше: x1.8\nНичья: ставка назад"),
    "darts": ("🎯", "Дартс", "Кидаешь ты, потом Бакси\nКто ближе к яблочку: x1.8\nНичья: ставка назад"),
    "bowl": ("🎳", "Боулинг", "Кидаешь ты, потом Бакси\nКто сбил больше: x1.8\nНичья: ставка назад"),
    "ball": ("🏀", "Баскетбол", "Кидаешь ты, потом Бакси\nТы попал, Бакси мимо: x1.8\nОба попали или оба мимо: ставка назад"),
    "goal": ("⚽", "Футбол", "Бьёшь ты, потом Бакси\nТы забил, Бакси мимо: x1.8\nОба забили или оба мимо: ставка назад"),
}
DUEL_WIN = 1.8   # выигрыш против Бакси
_recent: dict[int, deque] = {}


def parse_amount(text: str) -> int | None:
    """«1000», «1 000», «5к», «2кк», «1млн» → число."""
    t = (text or "").lower().replace(" ", "").replace("_", "")
    mult = 1
    for suffix, m in (("млн", 1_000_000), ("кк", 1_000_000), ("к", 1000), ("k", 1000)):
        if t.endswith(suffix):
            t, mult = t[: -len(suffix)], m
            break
    try:
        return int(float(t.replace(",", ".")) * mult)
    except ValueError:
        return None


async def check_and_take(user_id: int, name: str, amount: int, limits: bool = True) -> str:
    """'' если ставка принята и списана, иначе причина для служебного ответа.
    limits=False (слоты): без паузы и лимита в минуту, только сумма и деньги."""
    from bot import config
    from bot.economy import bank
    if await bank.overdue(user_id):
        return bank.BLOCKED
    if amount < BET_MIN or (amount > BET_MAX and user_id not in config.OWNER_IDS):   # владельцу без верхнего предела
        return f"Ставка от {catalog.num(BET_MIN)} до {catalog.money(BET_MAX)}"
    now = time.time()
    w = await store.wallet(user_id, name)
    if not limits:
        if not await store.spend(user_id, amount):
            return (f"💸 Не хватает на ставку\nУ тебя: {catalog.money(w['coins'])}, ставка {catalog.money(amount)}\n"
                    "Заработать: /work, /bonus")
        return ""
    if now - w["last_bet"] < PAUSE:
        return f"⏳ Следующая ставка через {int(PAUSE - (now - w['last_bet'])) + 1} сек"
    q = _recent.setdefault(user_id, deque())
    while q and now - q[0] > 60:
        q.popleft()
    if len(q) >= PER_MINUTE:
        return "⏳ Не больше 6 бросков в минуту, передохни"
    if w["coins"] < amount:
        return (f"💸 Не хватает на ставку\nУ тебя: {catalog.money(w['coins'])}, ставка {catalog.money(amount)}\n"
                "Заработать: /work, /bonus")
    if not await store.spend(user_id, amount):
        return "💸 Не хватает на ставку"
    q.append(now)
    await store.update_wallet(user_id, last_bet=now)
    return ""


def slot_symbols(value: int) -> list[int]:
    """Значение слота Telegram (1..64) → три барабана: 0 бар, 1 виноград, 2 лимон, 3 семёрка."""
    v = value - 1
    return [v % 4, v // 4 % 4, v // 16]


SLOT_ICONS = ["🍫", "🍇", "🍋", "7️⃣"]


def payout(game: str, value: int) -> tuple[float, str]:
    """Во сколько раз вернуть ставку (0: проиграл) и что выпало словами."""
    if game == "slot":
        s = slot_symbols(value)
        icons = "".join(SLOT_ICONS[x] for x in s)
        if s == [3, 3, 3]:
            return 25, f"{icons} ДЖЕКПОТ"
        if s[0] == s[1] == s[2]:
            return 5, f"{icons} три одинаковых"
        if s.count(3) == 2:
            return 1, f"{icons} две семёрки, ставка назад"
        return 0, icons
    return 0, str(value)


def duel_score(game: str, value: int) -> tuple[int, str]:
    """Очки броска для дуэли с Бакси и как это назвать. Баскет и футбол: только попал или мимо."""
    if game == "ball":
        return (1, "попал") if value >= 4 else (0, "мимо")
    if game == "goal":
        return (1, "гол") if value >= 3 else (0, "мимо")
    return value, str(value)


def duel(game: str, mine: int, bots: int) -> tuple[float, str]:
    """Бросок человека против броска Бакси: (множитель, что выпало словами)."""
    a, wa = duel_score(game, mine)
    b, wb = duel_score(game, bots)
    mult = DUEL_WIN if a > b else 1 if a == b else 0
    return mult, f"{wa}, у Бакси {wb}"


# ставки против Бакси (всё, кроме слотов): (чат, человек) → (игра, сумма, когда, бросок Бакси)
PENDING: dict[tuple[int, int], tuple[str, int, float, int]] = {}
CHAT_MAX = 10                    # не больше 10 бросков в ожидании в чате одновременно (слоты без лимита)


def chat_busy(chat_id: int) -> bool:
    now = time.time()
    waiting = sum(1 for (c, _), item in PENDING.items() if c == chat_id and now - item[2] <= THROW_TTL)
    return waiting >= CHAT_MAX
THROW_TTL = 30   # столько ждём бросок, потом ставка сгорает


def wait_throw(chat_id: int, user_id: int, game: str, amount: int, bot_value: int) -> None:
    PENDING[(chat_id, user_id)] = (game, amount, time.time(), bot_value)


def take_throw(chat_id: int, user_id: int, emoji: str) -> tuple[str, int, int] | None:
    """Бросок человека: если он ждал этот бросок, отдаём (игра, сумма, бросок Бакси) и снимаем ожидание."""
    item = PENDING.get((chat_id, user_id))
    if not item or GAMES[item[0]][0] != emoji or time.time() - item[2] > THROW_TTL:
        return None
    PENDING.pop((chat_id, user_id), None)
    return item[0], item[1], item[3]


def has_throw(chat_id: int, user_id: int) -> bool:
    item = PENDING.get((chat_id, user_id))
    return bool(item and time.time() - item[2] <= THROW_TTL)


async def burn_expired() -> list[tuple[int, int, int, str]]:
    """Не кинул за 30 секунд: ставка сгорает (Бакси уже кинул, ждать возврата нельзя). [(чат, человек, сумма, игра)].
    При перезапуске бота ставки «в воздухе» возвращает escrow: это не вина игрока."""
    out = []
    for (chat_id, user_id), (game, amount, ts, _bv) in list(PENDING.items()):
        if time.time() - ts > THROW_TTL:
            PENDING.pop((chat_id, user_id), None)
            from bot.economy import escrow
            await escrow.release(f"b:{chat_id}:{user_id}")
            out.append((chat_id, user_id, amount, game))
    return out


async def settle(user_id: int, amount: int, game: str, value: int, bot_value: int | None = None) -> tuple[int, str, float]:
    """Начисляет выигрыш. bot_value: бросок Бакси в дуэли. Возвращает (сколько вернули, что выпало, множитель)."""
    mult, what = payout(game, value) if bot_value is None else duel(game, value, bot_value)
    win = int(amount * mult)
    if win:
        await store.add_coins(user_id, win)
    return win, what, mult
