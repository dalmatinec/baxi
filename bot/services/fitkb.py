"""Кнопки никогда не обрезаются: фильтр на все сообщения бота с кнопками.

Ширина кнопок в Telegram равна ширине пузыря сообщения, а пузырь такой ширины, как самая длинная строка текста.
Короткий текст и длинные надписи на кнопках: Telegram режет надписи многоточием. Поэтому перед отправкой:
1) прикидываем ширину текста и нужную ширину каждого ряда кнопок (в «знаках», эмодзи считаем за 2);
2) ряд из нескольких кнопок, который не влезет даже в самый широкий пузырь, раскладываем по одной в ряд;
3) если пузырь уже, чем нужно кнопкам, дописываем в конец текста невидимые знаки (пустой шрифт Брайля),
   и пузырь становится шире. Видимый текст не меняется.
Работает только в группах и только для текстовых сообщений. Личку не трогаем: там раскладка как задумана."""

import html
import math
import re

MAXW = 36          # столько знаков влезает в самый широкий пузырь на телефоне в личке (замер по скрину)
MAXW_GROUP = 33    # в группе пузырь уже: слева аватарка
PAD = 1.5          # поля кнопки слева и справа, в знаках
BOLD = 1.0         # замер сделан по жирным надписям кнопок
FILL = "\u2800"    # пустой знак Брайля: невидимый, Telegram его не обрезает
_TAG = re.compile(r"<[^>]+>")
_ZERO = {0xFE0F, 0xFE0E, 0x200D, 0x200B}


def width(s: str) -> float:
    w = 0.0
    for ch in s:
        o = ord(ch)
        if o in _ZERO or 0x1F3FB <= o <= 0x1F3FF or 0xE0020 <= o <= 0xE007F:
            continue
        if o >= 0x1F000 or 0x2600 <= o <= 0x27BF or 0x2B00 <= o <= 0x2BFF or 0x2300 <= o <= 0x23FF:
            w += 2
        elif ch in " .,:;!|'il-()" or ch == FILL:
            w += 0.5
        elif ch.isupper():
            w += 1.1
        else:
            w += 1
    return w


def plain(text: str, is_html: bool) -> str:
    if not is_html:
        return text
    return html.unescape(_TAG.sub("", text.replace("<br>", "\n")))


def _need(row) -> float:
    return len(row) * (max(width(b.text) for b in row) * BOLD + PAD)


def layout(rows: list, maxw: int = MAXW) -> list:
    """Ряды, которые не влезут даже в самый широкий пузырь, по одной кнопке в ряд."""
    out = []
    for row in rows:
        if len(row) > 1 and _need(row) > maxw:
            out.extend([b] for b in row)
        else:
            out.append(list(row))
    return out


def fit(text: str, rows: list, is_html: bool = True, maxw: int = MAXW) -> tuple[str, list]:
    """(текст, ряды) → (текст с невидимым хвостом при нужде, ряды после раскладки)."""
    rows = layout(rows, maxw)
    if not rows or not text:
        return text, rows
    need = min(maxw, max(_need(r) for r in rows))
    lines = plain(text, is_html).split("\n")
    if min(maxw, max(width(x) for x in lines)) >= need:
        return text, rows
    tail = text.rstrip()
    block_end = is_html and re.search(r"</(blockquote|pre)>\s*$", tail)
    last = 0 if block_end else width(lines[-1].rstrip())
    add = max(1, math.ceil(need - last))
    return tail + FILL * add, rows


async def fit_requests(make_request, bot, method):
    """Фильтр на все запросы: текстовые сообщения с инлайн-кнопками подгоняем по ширине."""
    try:
        from aiogram.methods import EditMessageText, SendMessage
        from aiogram.types import InlineKeyboardMarkup
        if isinstance(method, (SendMessage, EditMessageText)):
            markup = method.reply_markup
            rows = getattr(markup, "inline_keyboard", None)
            if rows and isinstance(method.text, str):
                mode = method.parse_mode if isinstance(method.parse_mode, str) else ""
                chat = getattr(method, "chat_id", None)
                if not (isinstance(chat, str) or (isinstance(chat, int) and chat < 0)):
                    return await make_request(bot, method)   # личка как была: только чаты (игры, выбор игры)
                text, new_rows = fit(method.text, rows, mode.upper() == "HTML", MAXW_GROUP)
                if text != method.text or new_rows != rows:
                    method = method.model_copy(update={"text": text,
                                                       "reply_markup": InlineKeyboardMarkup(inline_keyboard=new_rows)})
    except Exception:
        pass
    return await make_request(bot, method)
