"""Гороскоп Бакси: «гороскоп» или /horo в чате. Только по команде, сам не шлёт.

Знак берём из дня рождения (тот же, что «мой др 12.05»): из этого чата, иначе из любого, где человек его писал.
Нет даты: бот просит написать 12.05 или 12.05.1998 и 5 минут ждёт ответ этого человека, потом сразу гороскоп.
Один гороскоп в сутки на человека во всех чатах (таблица horoscopes): повторно в тот же день бот только
напоминает, что новый будет завтра, ИИ не тратится. Текст пишет нейросеть в характере чата, 2-3 предложения,
вся карточка около 350-450 символов. Нейросеть недоступна: заготовка."""

import random
import re
import time
from datetime import datetime

from bot import ai, config, db, prompts

ASK_TTL = 5 * 60
_asked: dict[tuple[int, int], float] = {}   # (чат, человек) → когда попросили дату

# (до какого дня включительно 'MM-DD', знак, эмодзи); Козерог в начале и в конце года
SIGNS = [("01-19", "Козерог", "♑"), ("02-18", "Водолей", "♒"), ("03-20", "Рыбы", "♓"), ("04-19", "Овен", "♈"),
         ("05-20", "Телец", "♉"), ("06-20", "Близнецы", "♊"), ("07-22", "Рак", "♋"), ("08-22", "Лев", "♌"),
         ("09-22", "Дева", "♍"), ("10-22", "Весы", "♎"), ("11-21", "Скорпион", "♏"), ("12-21", "Стрелец", "♐"),
         ("12-31", "Козерог", "♑")]
FALLBACK = ["Сегодня звёзды за тебя, но не перегибай: удача любит тех, кто не выпендривается.",
            "День для тихих побед. Меньше споров в чате, больше дела, и вечер порадует.",
            "Кто-то сегодня проверит тебя на прочность. Не ведись, ответь спокойно и выиграешь.",
            "Деньги любят счёт: не трать на ерунду, к вечеру может прилететь приятный бонус.",
            "Хороший день написать тому, кому давно собирался. Звёзды говорят, ответят тепло."]
_DATE = re.compile(r"^\s*(\d{1,2})[./\-\s](\d{1,2})(?:[./\-\s](\d{2}|\d{4}))?\s*$")
CMD = re.compile(r"^\s*(/horo|/horoscope|гороскоп|мой гороскоп|(бакси|baksi)[,\s]+гороскоп)(@\w+)?\s*[!?.]*\s*$",
                 re.I)


def sign_of(mmdd: str) -> tuple[str, str]:
    for edge, name, icon in SIGNS:
        if mmdd <= edge:
            return name, icon
    return "Козерог", "♑"


def parse_date(text: str) -> str | None:
    """«12.05», «12.05.1998», «3/7/01» → 'MM-DD'. Год можно, но знаку он не нужен."""
    m = _DATE.match(text or "")
    if not m:
        return None
    day, month = int(m.group(1)), int(m.group(2))
    days_in = [31, 29, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31]
    if not 1 <= month <= 12 or not 1 <= day <= days_in[month - 1]:
        return None
    if m.group(3) and len(m.group(3)) == 4 and not 1900 <= int(m.group(3)) <= datetime.now().year:
        return None
    return f"{month:02d}-{day:02d}"


def today() -> str:
    return datetime.now(config.TZ).strftime("%Y-%m-%d")


def ask(chat_id: int, user_id: int) -> None:
    _asked[(chat_id, user_id)] = time.time()


def waiting(chat_id: int, user_id: int) -> bool:
    ts = _asked.get((chat_id, user_id))
    return bool(ts and time.time() - ts < ASK_TTL)


def done_asking(chat_id: int, user_id: int) -> None:
    _asked.pop((chat_id, user_id), None)


def task(name: str, sign: str) -> str:
    return (f"Составь гороскоп на сегодня для {name}, знак {sign}. Своими словами и в своём характере, "
            "по-дружески и с лёгким подколом, как будто правда читаешь звёзды: что ждёт сегодня, чего избегать, "
            "один совет. 2-3 коротких предложения, всего до 300 символов, без эмодзи, без списков, "
            "не упоминай, что это шутка или выдумка, не пиши название знака и дату.")


async def make(chat, user_id: int, name: str, mention_html: str, mmdd: str) -> str:
    """Карточка гороскопа (HTML). Сохраняется на сегодня, повторно не генерируется."""
    from bot.services import talk
    from bot.textutil import esc
    sign, icon = sign_of(mmdd)
    line = ""
    try:
        system, _ = await talk.context(chat)
        answer = await ai.chat([{"role": "system", "content": system},
                                {"role": "user", "content": task(name, sign)}], max_tokens=220, kind="horo")
        line = prompts.clean_reply(answer or "", chat["bot_name"], limit=420)
    except Exception:
        line = ""
    line = line or random.choice(FALLBACK)
    lucky = random.Random(f"{user_id}{today()}").randint(1, 99)
    html = (f"🔮 <b>Гороскоп на сегодня</b> · {mention_html}\n{icon} {sign}\n\n{esc(line)}\n\n"
            f"🍀 Счастливое число: <b>{lucky}</b>")
    await db.horoscope_put(user_id, today(), html)
    return html
