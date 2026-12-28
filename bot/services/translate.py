"""🌐 Переводчик и транслит через нейросеть (обработчик команд в handlers/voicetext.py, рядом с расшифровкой голосовых).

  переведи / перевод / /translate   ответом на сообщение или голосовое: перевод на русский
  переведи на английский            на указанный язык
  переведи <текст>                  без ответа: переводит сам текст
  транслит / /translit              казахский без казахских букв («салем калайсын») → «сәлем қалайсың»
Понимает казахский, написанный русскими или латинскими буквами. Только в чатах с тарифом."""

import re

from bot import ai
from bot.textutil import esc

_LANG = (r"(?:\s+на\s+(?P<lang>[а-яё\-]+(?:ский|цкий|ском|цком|ски|цки)|иврит|хинди|фарси|латынь|идиш|"
         r"суахили|english|kazakh|turkish))?")
# «переведи» и /translate: можно с языком и с текстом сразу после
ASK = re.compile(r"^\s*(?:бакси[,\s]+)?(?:/translate(?:@\w+)?|переведи(?:-ка)?)(?=\s|$|[:,])" + _LANG
                 + r"\s*[:,]?\s*(?P<text>.*)$", re.I | re.S)
# «перевод» только отдельным словом (можно «перевод на английский»): «перевод денег пришёл» не трогаем
ASK_SHORT = re.compile(r"^\s*(?:бакси[,\s]+)?перевод" + _LANG + r"\s*[!?.]*\s*$", re.I)
TRANSLIT = re.compile(r"^\s*(?:бакси[,\s]+)?(?:/translit(?:@\w+)?|транслит)(?=\s|$|[:,])\s*[:,]?\s*(?P<text>.*)$",
                      re.I | re.S)
MAX_IN = 3000


def parse(text: str) -> tuple[str, str, str] | None:
    """('tr' | 'tl', язык или '', текст после команды) или None."""
    t = (text or "").strip()
    m = TRANSLIT.match(t)
    if m:
        return "tl", "", m.group("text").strip()
    m = ASK.match(t) or ASK_SHORT.match(t)
    if m:
        return "tr", (m.group("lang") or "").strip(), (m.groupdict().get("text") or "").strip()
    return None


async def translate(text: str, lang: str = "") -> dict | None:
    """{'src': 'казахский', 'dst': 'русский', 'text': перевод, 'same': True, если уже на нужном языке}."""
    dst = f"на язык: {lang}" if lang else "на русский"
    msgs = [{"role": "system", "content": (
        "Ты переводчик. Переведи текст пользователя " + dst + ". Текст может быть на казахском, написанном русскими "
        "или латинскими буквами без казахских (салем калайсын, rahmet), со сленгом и ошибками: пойми смысл и переведи "
        "естественно, как сказал бы живой человек. Имена, ники и ссылки не переводи. "
        "Ответь только JSON: {\"src\": \"исходный язык по-русски, одним словом\", \"dst\": \"язык перевода по-русски\", "
        "\"text\": \"перевод\", \"same\": true если текст уже целиком на языке перевода, иначе false}.")},
        {"role": "user", "content": text[:MAX_IN]}]
    return await ai.chat_json_as("translate", msgs, max_tokens=1200, temperature=0.2)


async def translit(text: str) -> str | None:
    msgs = [{"role": "system", "content": (
        "Перепиши текст пользователя правильными буквами его языка, ничего не переводя. Казахский, написанный "
        "русскими или латинскими буквами без казахских, перепиши кириллицей с казахскими буквами (ә, ғ, қ, ң, ө, ұ, ү, "
        "һ, і): салем калайсын → сәлем қалайсың. Русские слова оставь как есть. Ответь только переписанным текстом.")},
        {"role": "user", "content": text[:MAX_IN]}]
    out = await ai.chat_as("translate", msgs, max_tokens=1200, temperature=0.1)
    return (out or "").strip() or None


def card(res: dict) -> str:
    src, dst = (res.get("src") or "?").lower(), (res.get("dst") or "русский").lower()
    return f"🌐 <b>Перевод</b> · {esc(src)} → {esc(dst)}\n\n{esc(res.get('text') or '')}"


def translit_card(src: str, out: str) -> str:
    return f"🔤 <b>Транслит</b>\n\n{esc(out)}"
