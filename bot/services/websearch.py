"""🌐 Поиск в интернете через Яндекс (Yandex Search API v2): Бакси отвечает на вопросы про свежие события
(кто выиграет ЛЧ, что с курсом, кто победил вчера) по результатам поиска, своими словами, как человек в теме.

Когда ищет: к боту обратились (тегнули, позвали, реплай), в сообщении вопрос, и нейросеть решила, что нужен
свежий факт. Сам влезая в разговор, не ищет. Включается в админке владельца сразу для всех чатов.
Лимиты в день: на человека, на чат и на весь бот (в админке). Одинаковый запрос 3 часа берётся из памяти.
Лимит кончился: отвечает без поиска, а в характере правило не выдумывать свежие факты.
Ключ: авторизованный ключ сервисного аккаунта (JSON) через админку, или YANDEX_SEARCH_KEY в .env. Цена: около 2.4 ₸ за запрос."""

import base64
import json
import logging
import re
import time
from datetime import datetime
from xml.etree import ElementTree

import httpx

from bot import config, db

log = logging.getLogger(__name__)

# облако в регионе Казахстан (kz.console.yandex.cloud): свой адрес API. Для российского облака:
# YANDEX_SEARCH_URL=https://searchapi.api.cloud.yandex.net/v2/web/search
URL = config.YANDEX_SEARCH_URL
PRICE_YANDEX = 2.4      # ₸ за запрос (480 ₽ за 1000 в рублях, в тенге примерно 2 400 ₸ за 1000)
# Источник: google (Google Новости, бесплатно, без ключа) или yandex (Search API, в облаке Казахстан не работает:
# там поиск «не реализован», проверено 08.12.2026; работает в облаке Россия по API-ключу)
PROVIDER = config.SEARCH_PROVIDER
PRICE = PRICE_YANDEX if PROVIDER == "yandex" else 0.0
GNEWS = "https://news.google.com/rss/search"
CACHE_TTL = 3 * 3600
DEFAULTS = {"on": 0, "user_day": 5, "chat_day": 30, "bot_day": 300, "notify": 1}
STEPS = {"user_day": (3, 5, 10, 20), "chat_day": (10, 20, 30, 50, 100), "bot_day": (100, 200, 300, 500)}

_cache: dict[str, tuple[float, list[dict]]] = {}
_client: httpx.AsyncClient | None = None
_iam: tuple[str, float] = ("", 0.0)


# ---------- доступ к Яндексу ----------
# Два способа. API-ключ (YANDEX_SEARCH_KEY): в облаке региона Россия. В облаке Казахстан у API-ключей нет области
# для поиска, поэтому там авторизованный ключ сервисного аккаунта: JSON-файл, загружается через админку бота
# (🌐 Поиск → 🔑 Ключ) и лежит в data/yandex_search_key.json. По нему бот сам получает IAM-токен на час.

def key_file():
    from pathlib import Path
    return Path(config.YANDEX_SEARCH_KEY_FILE) if config.YANDEX_SEARCH_KEY_FILE else config.DATA_DIR / "yandex_search_key.json"


def load_key() -> dict | None:
    try:
        data = json.loads(key_file().read_text())
    except (OSError, ValueError):
        return None
    return data if all(data.get(k) for k in ("id", "service_account_id", "private_key")) else None


def check_key(raw: bytes) -> dict | None:
    """Проверить JSON авторизованного ключа: id, service_account_id, private_key."""
    try:
        data = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, ValueError):
        return None
    ok = isinstance(data, dict) and all(data.get(k) for k in ("id", "service_account_id", "private_key"))
    return data if ok and "PRIVATE KEY" in data["private_key"] else None


def save_key(data: dict) -> None:
    import os
    path = key_file()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data))
    os.chmod(path, 0o600)
    global _iam
    _iam = ("", 0.0)


async def folder() -> str:
    return config.YANDEX_FOLDER_ID or (await db.kv_get("search_folder") or "")


async def ready() -> bool:
    if PROVIDER != "yandex":
        return True
    return bool((config.YANDEX_SEARCH_KEY or load_key()) and await folder())


def available() -> bool:
    """Без базы (для синхронных мест): есть ключ хоть какой-то. Каталог проверяет ready()."""
    return PROVIDER != "yandex" or bool(config.YANDEX_SEARCH_KEY or load_key())


async def google_news(query: str, limit: int = 8) -> list[dict] | None:
    """Поиск по Google Новостям: открытая RSS-лента, без ключа. Свежие статьи: заголовок, издание, дата."""
    from datetime import datetime as _dt

    from bot.services import news
    try:
        resp = await _http().get(GNEWS, params={"q": query[:200], "hl": "ru", "gl": "KZ", "ceid": "KZ:ru"},
                                 headers={"User-Agent": "Mozilla/5.0 (compatible; baxi-bot/1.0)"})
        if resp.status_code != 200:
            log.warning("Google Новости ответили %s: %s", resp.status_code, resp.text[:200])
            return None
        items = news.parse_feed(resp.text)
    except (httpx.HTTPError, ElementTree.ParseError, ValueError) as exc:
        log.warning("Google Новости недоступны: %s", exc)
        return None
    items.sort(key=lambda x: x["ts"], reverse=True)
    out = []
    for it in items[:limit]:
        day = _dt.fromtimestamp(it["ts"], config.TZ).strftime("%d.%m.%Y") if it["ts"] else ""
        head = it["title"].rsplit(" - ", 1)[0][:30]
        text = it["text"] if it["text"] and head not in it["text"] else ""   # в ленте Google текст обычно = заголовок
        out.append({"title": it["title"], "url": it["link"], "text": text, "date": day})
    return out


TAVILY = "https://api.tavily.com/search"
_MD_LINK = re.compile(r"!?\[([^\]]*)\]\([^)]*\)")
_MD_MARKS = re.compile(r"(^|\s)#{1,6}\s|[*_`>|]{1,3}|\s-{3,}\s")


def clean_md(text: str) -> str:
    """Без разметки сайтов: заголовки #, звёздочки, ссылки [текст](адрес) становятся просто текстом."""
    text = _MD_LINK.sub(r"\1", text or "")
    return " ".join(_MD_MARKS.sub(" ", text).split())
_tavily_off_until = 0.0   # Tavily сказал «лимит кончился»: до конца часа сразу Google Новости


async def tavily(query: str) -> list[dict] | None:
    """Умный поиск по всему интернету (Tavily): готовые выжимки текста. 1 000 бесплатных в месяц."""
    global _tavily_off_until
    if not config.TAVILY_API_KEY or time.time() < _tavily_off_until:
        return None
    try:
        resp = await _http().post(TAVILY, headers={"Authorization": f"Bearer {config.TAVILY_API_KEY}"},
                                  json={"query": query[:400], "search_depth": "basic", "max_results": 5,
                                        "include_answer": False, "topic": "general"})
        if resp.status_code != 200:
            log.warning("Tavily ответил %s: %s", resp.status_code, resp.text[:200])
            if resp.status_code in (401, 429, 432, 433):   # ключ, частота или кончились бесплатные кредиты
                _tavily_off_until = time.time() + 3600
            return None
        items = resp.json().get("results") or []
    except (httpx.HTTPError, ValueError) as exc:
        log.warning("Tavily недоступен: %s", exc)
        return None
    out = []
    for it in items[:5]:
        if not isinstance(it, dict) or not it.get("url"):
            continue
        day = str(it.get("published_date") or "")[:10]
        out.append({"title": str(it.get("title") or "")[:200], "url": it["url"],
                    "text": clean_md(str(it.get("content") or ""))[:500], "date": day})
    return out


def source_name() -> str:
    if PROVIDER == "yandex":
        return "Яндекс"
    return "Tavily, запасной Google Новости" if config.TAVILY_API_KEY else "Google Новости"


async def find(query: str) -> list[dict] | None:
    if PROVIDER == "yandex":
        return await yandex(query)
    return await tavily(query) or await google_news(query)


async def _iam_token() -> str | None:
    global _iam
    if _iam[0] and time.time() < _iam[1]:
        return _iam[0]
    key = load_key()
    if not key:
        return None
    import jwt
    now = int(time.time())
    signed = jwt.encode({"aud": config.YANDEX_IAM_URL, "iss": key["service_account_id"], "iat": now,
                         "exp": now + 3600}, key["private_key"], algorithm="PS256", headers={"kid": key["id"]})
    try:
        resp = await _http().post(config.YANDEX_IAM_URL, json={"jwt": signed})
        if resp.status_code != 200:
            log.warning("IAM-токен не получен %s: %s", resp.status_code, resp.text[:300])
            return None
        token = resp.json()["iamToken"]
    except (httpx.HTTPError, ValueError, KeyError) as exc:
        log.warning("IAM-токен не получен: %s", exc)
        return None
    _iam = (token, time.time() + 50 * 60)
    return token


async def _auth() -> str | None:
    if config.YANDEX_SEARCH_KEY:
        return f"Api-Key {config.YANDEX_SEARCH_KEY}"
    token = await _iam_token()
    return f"Bearer {token}" if token else None


def _http() -> httpx.AsyncClient:
    global _client
    if _client is None:
        _client = httpx.AsyncClient(timeout=15)
    return _client


async def settings() -> dict:
    try:
        saved = json.loads(await db.kv_get("search_cfg") or "{}")
    except ValueError:
        saved = {}
    return {**DEFAULTS, **{k: v for k, v in saved.items() if k in DEFAULTS}}


async def save(**changes) -> dict:
    cur = await settings()
    cur.update({k: v for k, v in changes.items() if k in DEFAULTS})
    await db.kv_set("search_cfg", json.dumps(cur))
    return cur


# ---------- счётчики ----------

def _today() -> str:
    return datetime.now(config.TZ).strftime("%Y-%m-%d")


async def usage(day: str | None = None) -> dict:
    try:
        return json.loads(await db.kv_get("search_day:" + (day or _today())) or "{}")
    except ValueError:
        return {}


async def month_total() -> int:
    return int(await db.kv_get("search_month:" + _today()[:7]) or 0)


async def _count(chat_id: int, user_id: int) -> dict:
    u = await usage()
    u["total"] = u.get("total", 0) + 1
    u.setdefault("chats", {})[str(chat_id)] = u.get("chats", {}).get(str(chat_id), 0) + 1
    u.setdefault("users", {})[str(user_id)] = u.get("users", {}).get(str(user_id), 0) + 1
    await db.kv_set("search_day:" + _today(), json.dumps(u))
    await db.kv_set("search_month:" + _today()[:7], str(await month_total() + 1))
    return u


async def allowed(chat_id: int, user_id: int) -> bool:
    cfg, u = await settings(), await usage()
    return (u.get("total", 0) < cfg["bot_day"] and u.get("chats", {}).get(str(chat_id), 0) < cfg["chat_day"]
            and u.get("users", {}).get(str(user_id), 0) < cfg["user_day"])


# ---------- запрос к Яндексу ----------

def parse_xml(xml: str, limit: int = 5) -> list[dict]:
    """Ответ Яндекса в XML: doc → url, title, headline, passages."""
    def text(doc, tag: str) -> str:
        el = doc.find(tag)
        return " ".join("".join(el.itertext()).split()) if el is not None else ""

    root = ElementTree.fromstring(xml)
    out = []
    for doc in root.iter("doc"):
        passages = [" ".join("".join(p.itertext()).split()) for p in doc.iter("passage")]
        url = text(doc, "url")
        if not url:
            continue
        out.append({"title": text(doc, "title"), "url": url,
                    "text": " ".join(passages) or text(doc, "headline"), "date": doc.get("modtime", "")})
        if len(out) >= limit:
            break
    return out


async def yandex(query: str) -> list[dict] | None:
    """Результаты поиска или None, если Яндекс не ответил."""
    auth = await _auth()
    if not auth:
        return None
    body = {"query": {"searchType": "SEARCH_TYPE_RU", "queryText": query[:400]},
            "groupSpec": {"groupsOnPage": "5"},
            "folderId": await folder(), "responseFormat": "FORMAT_XML"}
    try:
        if config.YANDEX_SEARCH_GRPC:   # облако Казахстан: поиск только через gRPC, по REST там любой адрес 404
            raw = await _grpc_search(body, auth)
            return parse_xml(raw) if raw is not None else None
        resp = await _http().post(URL, json=body, headers={"Authorization": auth})
        if resp.status_code != 200:
            log.warning("Поиск Яндекса ответил %s: %s", resp.status_code, resp.text[:300])
            return None
        return parse_xml(base64.b64decode(resp.json().get("rawData", "")).decode("utf-8", "replace"))
    except (httpx.HTTPError, ValueError, ElementTree.ParseError) as exc:
        log.warning("Поиск Яндекса недоступен: %s", exc)
        return None


_stub = None


async def _grpc_search(body: dict, auth: str) -> str | None:
    """Поиск через gRPC (WebSearchService.Search). Запрос собирается из того же словаря, что и для REST."""
    global _stub
    import grpc
    from google.protobuf import json_format
    from yandex.cloud.searchapi.v2 import search_service_pb2 as svc
    from yandex.cloud.searchapi.v2 import search_service_pb2_grpc as svc_grpc
    if _stub is None:
        channel = grpc.aio.secure_channel(config.YANDEX_SEARCH_GRPC, grpc.ssl_channel_credentials())
        _stub = svc_grpc.WebSearchServiceStub(channel)
    req = json_format.ParseDict(body, svc.WebSearchRequest())
    try:
        resp = await _stub.Search(req, metadata=(("authorization", auth),), timeout=20)
    except grpc.aio.AioRpcError as exc:
        log.warning("Поиск Яндекса (gRPC) ответил %s: %s", exc.code().name, (exc.details() or "")[:300])
        return None
    return resp.raw_data.decode("utf-8", "replace")


def _key(query: str) -> str:
    return " ".join(re.findall(r"[\wё]+", query.lower()))


def _is_cached(query: str) -> bool:
    hit = _cache.get(_key(query))
    return bool(hit and time.time() - hit[0] < CACHE_TTL)


async def search(query: str) -> tuple[list[dict] | None, bool]:
    """(результаты, из памяти ли). Одинаковый запрос 3 часа не ищем заново."""
    key = _key(query)
    hit = _cache.get(key)
    if hit and time.time() - hit[0] < CACHE_TTL:
        return hit[1], True
    found = await find(query)
    if found:
        _cache[key] = (time.time(), found)
        if len(_cache) > 500:
            for k in sorted(_cache, key=lambda k: _cache[k][0])[:100]:
                _cache.pop(k, None)
    return found, False


# ---------- нужно ли искать ----------

_QWORDS = re.compile(r"^(?:\S+[,\s]+)?(?:а\s+|и\s+|слушай\s+|скажи\s+)?(кто|что|когда|где|сколько|какой|какая|какое|"
                     r"какие|почему|зачем|чей|чья|чьи|правда|будет|есть|был|была|были|выиграл|победил)\b", re.I)
_FRESH = re.compile(r"новост|сейчас|сегодня|вчера|завтра|последн|недавно|202\d|матч|чемпионат|лиг[аиу]|турнир|"
                    r"счёт|счет|выигра|победи|финал|выбор|курс|цена|стоит|вышел|выйдет|релиз|умер|случилось|"
                    r"происходит|президент|премьер|министр|акци", re.I)


def looks_like_question(text: str) -> bool:
    t = (text or "").strip()
    if len(t) < 8 or len(t) > 400:
        return False
    return "?" in t or bool(_QWORDS.match(t)) or bool(_FRESH.search(t))


async def decide(text: str, history: str = "") -> str | None:
    """Нейросеть решает, нужен ли поиск. Возвращает поисковый запрос или None."""
    from bot import ai
    today = datetime.now(config.TZ).strftime("%d.%m.%Y")
    system = ("Реши, нужен ли поиск в интернете, чтобы ответить на последнее сообщение в чате. Нужен, только если "
              "вопрос про свежие события или факты, которые меняются: новости, спорт (матчи, турниры, трансферы, "
              "кто фаворит), цены, выборы, релизы, кто сейчас на посту, что случилось. Не нужен для болтовни, "
              "мнений, шуток, советов, вопросов о людях из чата, о самом боте, о погоде и курсах валют. "
              f"Сегодня {today}. Ответ строго JSON: "
              '{"search": true или false, "query": "короткий поисковый запрос на русском, с годом если важно"}')
    data = await ai.chat_json_as("search", [{"role": "system", "content": system},
                                            {"role": "user", "content": (history[-800:] + "\n\n" if history else "")
                                             + "Сообщение: " + text[:400]}],
                                 max_tokens=80, temperature=0.1)
    if not data or not data.get("search"):
        return None
    q = str(data.get("query") or "").strip()
    return q[:200] or None


def facts_block(query: str, found: list[dict]) -> str:
    today = datetime.now(config.TZ).strftime("%d.%m.%Y")
    lines = [f"{i}. " + (f"[{r['date']}] " if r.get("date") else "") + r["title"]
             + (f": {r['text'][:350]}" if r.get("text") else "") for i, r in enumerate(found, 1)]
    return (f"\nСвежие данные из интернета на сегодня ({today}) по запросу: {query}\n" + "\n".join(lines) +
            "\nОтвечай, опираясь на эти данные, своими словами и коротко, как человек, который следит за новостями. "
            "Не называй сайты и ссылки и не говори, что искал в интернете. Если ответа в данных нет, честно скажи, "
            "что точно не знаешь, и ничего не выдумывай.")


async def facts_for(bot, chat, message, text: str, history: str = "") -> str:
    """Готовый блок для нейросети или пустая строка: поиск выключен, не нужен, лимит или Яндекс не ответил."""
    if not looks_like_question(text) or not await ready():
        return ""
    cfg = await settings()
    if not cfg["on"]:
        return ""
    user_id = message.from_user.id if message.from_user else 0
    chat_id = chat["chat_id"]
    if not await allowed(chat_id, user_id):
        return ""
    query = await decide(text, history)
    if not query:
        return ""
    found, cached = await search(query)
    if not found:
        return ""
    if not cached:
        u = await _count(chat_id, user_id)
        if cfg["notify"]:
            from bot import notify
            from bot.textutil import esc
            who = esc(message.from_user.full_name) if message.from_user else "кто-то"
            await notify.owners(bot, f"🌐 <b>Поиск</b> · {esc(chat['title'] or 'чат')}\n{who}: {esc(text[:150])}\n"
                                     f"Запрос: <code>{esc(query)}</code>\n"
                                     f"Сегодня {u['total']}/{cfg['bot_day']} · в чате "
                                     f"{u['chats'][str(chat_id)]}/{cfg['chat_day']}"
                                     + (f" · ≈{u['total'] * PRICE:.0f} ₸" if PRICE else ""))
    return facts_block(query, found)


# ---------- 🔎 «Бакси, загугли ...» и /search ...: поиск на любой запрос, ответ карточкой ----------

_CMD = re.compile(r"^\s*(?:/search(?:@\w+)?|загугли|погугли|поищи(?:\s+в\s+интернете)?|найди\s+в\s+интернете|"
                  r"найди\s+в\s+гугле)\s*[,:]?\s+(?P<q>.{2,300})$", re.I | re.S)


def command(text: str, addressed: bool) -> str | None:
    """Что искать или None. Без обращения к боту только командой /search."""
    t = (text or "").strip()
    m = _CMD.match(t)
    if not m or (not addressed and not t.lower().startswith("/search")):
        return None
    return m.group("q").strip(" ?!.")


def _source(r: dict) -> str:
    from urllib.parse import urlparse
    title = r.get("title") or ""
    if " - " in title and "news.google" in r.get("url", ""):
        return title.rsplit(" - ", 1)[1].strip()[:30]
    host = urlparse(r.get("url", "")).netloc.removeprefix("www.")
    return host[:30] or "источник"


async def card(bot, chat, message, query: str) -> str:
    """Карточка ответа: короткий ответ нейросети по найденному и до 3 источников со ссылками."""

    from bot import ai
    from bot.textutil import esc
    cfg = await settings()
    if not cfg["on"] or not await ready():
        return "🔎 Поиск сейчас выключен"
    if ai.gate is not None and not ai.gate(chat):
        return "🔎 Поиск работает только в чатах с подпиской"
    user_id = message.from_user.id if message.from_user else 0
    if not _is_cached(query) and not await allowed(chat["chat_id"], user_id):
        return "🔎 На сегодня поиск закончился, приходи завтра"
    found, cached = await search(query)
    if not found:
        return "🔎 Ничего не нашёл, попробуй сформулировать иначе"
    if not cached:
        u = await _count(chat["chat_id"], user_id)
        if cfg["notify"]:
            from bot import notify
            who = esc(message.from_user.full_name) if message.from_user else "кто-то"
            await notify.owners(bot, f"🔎 <b>Загугли</b> · {esc(chat['title'] or 'чат')}\n{who}: <code>{esc(query)}</code>\n"
                                     f"Сегодня {u['total']}/{cfg['bot_day']}")
    return await render_card(query, found)


async def render_card(query: str, found: list[dict]) -> str:
    """Короткий ответ нейросети по найденному и до 3 источников, по шаблону «🔎 Карточка поиска»."""
    import html as _html

    from bot import ai
    from bot.services import texts
    from bot.textutil import esc
    today = datetime.now(config.TZ).strftime("%d.%m.%Y")
    lines = "\n".join(f"{i}. " + (f"[{r['date']}] " if r.get("date") else "") + r["title"]
                      + (f": {r['text'][:400]}" if r.get("text") else "") for i, r in enumerate(found, 1))
    answer = await ai.chat_as("search", [
        {"role": "system", "content": f"Сегодня {today}. Ответь на запрос по найденным результатам поиска: 2-3 коротких "
                                      "предложения по сути, только факты из результатов, без вступлений и без ссылок. "
                                      "Если ответа в результатах нет, так и скажи одной фразой. Без кавычек-ёлочек "
                                      "и длинных тире."},
        {"role": "user", "content": f"Запрос: {query}\n\nРезультаты:\n{lines}"}], max_tokens=300, temperature=0.3)
    answer = (answer or (found[0].get("text") or found[0]["title"])).replace("«", "").replace("»", "").replace("—", "-")
    links = " · ".join(f'<a href="{_html.escape(r["url"], quote=True)}">{esc(_source(r))}</a>' for r in found[:3])
    return await texts.render("search_card", запрос=esc(query[:120]), ответ=esc(answer.strip()[:900]),
                              источники=links)
