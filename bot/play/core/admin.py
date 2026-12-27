"""Админка игр (/admin → 🎮 Игры): настройки каждой игры и библиотека картинок.

Картинки: игра → раздел → листаешь ◀️ ▶️, ✏️ меняешь описание, 🗑 удаляешь, ➕ добавляешь сколько угодно.
Добавление: шлёшь фото сразу с подписью снизу (по одному или альбомом, у каждого фото своя подпись):
портреты: 28 лет, повар, усы; места и предметы: название; лоты: название, серия; убежище: 1, 2 или 3."""

import logging

from aiogram import Bot, F, Router
from aiogram.types import CallbackQuery, InputMediaPhoto, Message

from bot import play
from bot.play.core import store
from bot.play.core.lobby import kb
from bot.textutil import esc

log = logging.getLogger(__name__)
router = Router(name="play_admin")
_w: dict[int, dict] = {}            # мастер добавления: владелец → состояние
KIND_HINT = {"person": "возраст, род деятельности, особые приметы", "title": "название",
             "lot": "название и серия", "stage": "стадия 1, 2 или 3"}


def _cats(game) -> list[tuple[str, str, str]]:
    return game.INFO.get("images", [])


def _cat(game, cat: str) -> tuple[str, str, str] | None:
    return next((c for c in _cats(game) if c[0] == cat), None)


async def _text(cb: CallbackQuery, text: str, markup) -> None:
    """Текстовый экран. Если сейчас открыто фото, удаляем его и шлём текст."""
    await cb.answer()
    if cb.message.photo:
        try:
            await cb.message.delete()
        except Exception:
            pass
        await cb.message.answer(text, parse_mode="HTML", reply_markup=markup)
        return
    try:
        await cb.message.edit_text(text, parse_mode="HTML", reply_markup=markup)
    except Exception as exc:
        if "not modified" not in str(exc):
            await cb.message.answer(text, parse_mode="HTML", reply_markup=markup)


async def _photo(cb: CallbackQuery, file_id: str, caption: str, markup) -> None:
    await cb.answer()
    if cb.message.photo:
        try:
            await cb.message.edit_media(InputMediaPhoto(media=file_id, caption=caption, parse_mode="HTML"),
                                        reply_markup=markup)
            return
        except Exception as exc:
            if "not modified" in str(exc):
                return
    try:
        await cb.message.delete()
    except Exception:
        pass
    await cb.message.answer_photo(file_id, caption=caption, parse_mode="HTML", reply_markup=markup)


# ---------- раздел Игры ----------

async def menu_screen() -> tuple[str, object]:
    lines = ["🎮 <b>Игры</b>\n", "Большие игры в чатах. Нажми игру: настройки, правила и картинки.\n"]
    rows, line = [], []
    for m in play.games():
        i = m.INFO
        n = sum((await store.counts(i["key"])).values())
        cfg = await m.settings() if hasattr(m, "settings") else {"on": 1}
        lines.append(f"{'✅' if cfg.get('on', 1) else '❌'} {i['emoji']} <b>{esc(i['title'])}</b> · картинок {n}")
        line.append((f"{i['emoji']} {i['button']}", f"pg:g:{i['key']}"))
        if len(line) == 2:
            rows.append(line)
            line = []
    if line:
        rows.append(line)
    try:
        from bot import seasonal
        extra = list(seasonal.settings_buttons())
    except ImportError:
        extra = []
    rows += [extra[i:i + 2] for i in range(0, len(extra), 2)]
    rows.append([("🏠 Главная", "menu")])
    return "\n".join(lines), kb(rows)


@router.callback_query(F.data == "pg:menu")
async def cb_menu(cb: CallbackQuery) -> None:
    _w.pop(cb.from_user.id, None)
    await _text(cb, *await menu_screen())


async def game_screen(m) -> tuple[str, object]:
    i = m.INFO
    counts = await store.counts(i["key"])
    pics = " · ".join(f"{t} {counts.get(c, 0)}" for c, t, _ in _cats(m)) or "не нужны"
    text = (f"{i['emoji']} <b>{esc(i['title'])}</b>\n\n{i['about']}\n\n"
            f"👥 {i['min']}-{i['max']} игроков · ⏱ {i['time']}\n🖼 Картинки: {pics}")
    rows = []
    if hasattr(m, "admin_view"):
        extra_text, extra_rows = await m.admin_view()
        text += "\n\n" + extra_text
        rows += extra_rows
    rows.append([("🚀 Запустить в чат", f"pg:L:{i['key']}:0", "success")])
    rows.append([("🖼 Картинки", f"pi:c:{i['key']}"), ("📖 Правила", f"pg:r:{i['key']}")])
    rows.append([("⬅️ Игры", "pg:menu")])
    return text, kb(rows)


# ---------- запуск в чат из админки ----------

LAUNCH_WAIT = 300      # набор 5 минут: чату нужно время заметить
PAGE = 8


def _short(title: str, n: int = 26) -> str:
    title = (title or "без названия").strip()
    return title if len(title) <= n else title[:n - 1].rstrip() + "…"


async def launch_screen(m, page: int) -> tuple[str, object]:
    from bot import db
    from bot.play.core import lobby as lb
    i = m.INFO
    chats = [c for c in await db.list_chats() if c["chat_id"] < 0]
    pages = max(1, (len(chats) + PAGE - 1) // PAGE)
    page = max(0, min(page, pages - 1))
    rows = []
    for c in chats[page * PAGE:(page + 1) * PAGE]:
        busy = "⏳ " if lb.get(c["chat_id"]) else ""
        rows.append([(busy + _short(c["title"]), f"pg:LG:{i['key']}:{c['chat_id']}")])
    if pages > 1:
        rows.append([("◀️", f"pg:L:{i['key']}:{(page - 1) % pages}"), ("▶️", f"pg:L:{i['key']}:{(page + 1) % pages}")])
    rows.append([("⬅️ Назад", f"pg:g:{i['key']}")])
    text = (f"🚀 <b>{i['emoji']} {esc(i['title'])}: запуск в чат</b>\n\n"
            f"Выбери чат. Бакси сам позовёт людей, объяснит, как играть, и откроет набор на "
            f"{LAUNCH_WAIT // 60} минут.\nИтог набора пришлю сюда: сколько нажали, сколько дошли до игры.\n\n"
            f"<i>Работает в любом чате, даже без тарифа. ⏳ значит там уже идёт игра.</i>"
            + (f"\n\nСтраница {page + 1} из {pages}" if pages > 1 else ""))
    return text, kb(rows)


def invite_text(m) -> str:
    import random
    i = m.INFO
    phrase = random.choice(i.get("invite") or [f"Кто со мной в игру {i['emoji']} {i['title']}? Собираю игроков."])
    how = i.get("how") or []
    text = phrase
    if how:
        text += "\n\n<b>Как играть:</b>\n" + "\n".join(how)
    return text + f"\n\n👥 Нужно минимум {i['min']}, набор {LAUNCH_WAIT // 60} минут."


@router.callback_query(F.data.startswith("pg:L:"))
async def cb_launch(cb: CallbackQuery) -> None:
    _, _, key, page = cb.data.split(":")
    m = play.game(key)
    if m:
        await _text(cb, *await launch_screen(m, int(page)))


@router.callback_query(F.data.startswith("pg:LG:"))
async def cb_launch_go(cb: CallbackQuery, bot: Bot) -> None:
    from bot import db
    from bot.play.core import lobby as lb
    _, _, key, chat_id = cb.data.split(":")
    m = play.game(key)
    chat = await db.get_chat(int(chat_id)) if m else None
    if chat is None:
        return await cb.answer("Чат не найден", show_alert=True)
    await store.ensure()
    if hasattr(m, "settings") and not (await m.settings()).get("on", 1):
        return await cb.answer("Эта игра выключена. Включи её на экране игры", show_alert=True)
    err = await lb.open_lobby(bot, chat["chat_id"], chat["title"] or "", m, cb.from_user.id, "Бакси",
                              wait=LAUNCH_WAIT, join_host=False, report_to=cb.from_user.id, intro=invite_text(m))
    if err:
        return await cb.answer(err, show_alert=True)
    await _text(cb, f"✅ <b>Набор открыт</b> в чате {esc(chat['title'] or '')}\n\n"
                    f"Бакси позвал людей и объяснил правила. Через {LAUNCH_WAIT // 60} минут игра начнётся, "
                    f"если наберётся минимум {m.INFO['min']}. Итог пришлю сюда.\n\n"
                    f"<i>Начать раньше или отменить можно кнопками ▶️ Старт и ✖️ Отмена под набором в чате.</i>",
                kb([[("⬅️ К игре", f"pg:g:{key}"), ("🚀 Ещё чат", f"pg:L:{key}:0")]]))


@router.callback_query(F.data.startswith("pg:g:"))
async def cb_game(cb: CallbackQuery) -> None:
    m = play.game(cb.data.split(":")[2])
    if m:
        _w.pop(cb.from_user.id, None)
        await _text(cb, *await game_screen(m))


@router.callback_query(F.data.startswith("pg:r:"))
async def cb_rules(cb: CallbackQuery) -> None:
    m = play.game(cb.data.split(":")[2])
    if m:
        from bot.play.core.handlers import rules_text
        await _text(cb, rules_text(m), kb([[("⬅️ Назад", f"pg:g:{m.INFO['key']}")]]))


@router.callback_query(F.data.startswith("pg:s:"))
async def cb_setting(cb: CallbackQuery) -> None:
    """pg:s:<игра>:<настройка>: игра сама меняет значение по кругу (admin_toggle) и показываем экран заново."""
    _, _, key, field = cb.data.split(":", 3)
    m = play.game(key)
    if m and hasattr(m, "admin_toggle"):
        await m.admin_toggle(field)
        await _text(cb, *await game_screen(m))


# ---------- картинки ----------

async def cats_screen(m) -> tuple[str, object]:
    i = m.INFO
    counts = await store.counts(i["key"])
    lines = [f"🖼 <b>Картинки: {esc(i['title'])}</b>\n"]
    btns = []
    for cat, title, kind in _cats(m):
        lines.append(f"{title}: <b>{counts.get(cat, 0)}</b> <i>({KIND_HINT[kind]})</i>")
        btns.append((f"{title} {counts.get(cat, 0)}", f"pi:v:{i['key']}:{cat}:0"))
    lines.append("\n<i>Картинок может быть сколько угодно. Нет картинок в разделе: игра идёт текстом.</i>")
    rows = [btns[k:k + 2] for k in range(0, len(btns), 2)] + [[("⬅️ Назад", f"pg:g:{i['key']}")]]
    return "\n".join(lines), kb(rows)


@router.callback_query(F.data.startswith("pi:c:"))
async def cb_cats(cb: CallbackQuery) -> None:
    m = play.game(cb.data.split(":")[2])
    if m:
        _w.pop(cb.from_user.id, None)
        await _text(cb, *await cats_screen(m))


async def _view(cb: CallbackQuery, key: str, cat: str, idx: int) -> None:
    m = play.game(key)
    c = _cat(m, cat) if m else None
    if c is None:
        return await cb.answer()
    items = await store.images(key, cat)
    back = ("⬅️ Разделы", f"pi:c:{key}")
    add = ("➕ Добавить картинки", f"pi:a:{key}:{cat}", "success")
    if not items:
        return await _text(cb, f"{c[1]}: <b>пусто</b>\n\nНажми ➕ и пришли фото. Описание: {KIND_HINT[c[2]]}.",
                           kb([[add], [back]]))
    idx %= len(items)
    row = items[idx]
    female = cat in ("women",)
    caption = (f"{c[1]}, <b>{idx + 1} из {len(items)}</b>\n\n{_card(row, c[2], female)}")
    n = len(items)
    rows = [[("◀️", f"pi:v:{key}:{cat}:{(idx - 1) % n}"), ("▶️", f"pi:v:{key}:{cat}:{(idx + 1) % n}")],
            [("✏️ Описание", f"pi:e:{row['id']}"), ("🗑 Удалить", f"pi:d:{row['id']}")],
            [add], [back]]
    await _photo(cb, row["file_id"], caption, kb(rows))


def _card(row, kind: str, female: bool = False) -> str:
    if kind == "person":
        return (f"🎂 Возраст: <b>{store.age_text(row['age'], female) or 'не указан'}</b>\n💼 Род деятельности: "
                f"<b>{esc(row['job']) or 'не указан'}</b>\n🔎 Особые приметы: <b>{esc(row['marks']) or 'нет'}</b>")
    if kind == "lot":
        return f"🏷 Название: <b>{esc(row['title']) or 'нет'}</b>\n📚 Серия: <b>{esc(row['series']) or 'нет'}</b>"
    if kind == "stage":
        return f"🏗 Стадия: <b>{row['stage'] or 'не указана'}</b>"
    return f"🏷 Название: <b>{esc(row['title']) or 'нет'}</b>"


@router.callback_query(F.data.startswith("pi:v:"))
async def cb_view(cb: CallbackQuery) -> None:
    _, _, key, cat, idx = cb.data.split(":")
    _w.pop(cb.from_user.id, None)
    await _view(cb, key, cat, int(idx))


@router.callback_query(F.data.startswith("pi:d:"))
async def cb_delete(cb: CallbackQuery) -> None:
    row = await store.get_image(int(cb.data.split(":")[2]))
    if row is None:
        return await cb.answer("Уже удалена")
    await cb.answer()
    await cb.message.edit_reply_markup(reply_markup=kb([
        [("🗑 Да, удалить", f"pi:dd:{row['id']}", "danger"), ("Отмена", f"pi:v:{row['game']}:{row['cat']}:0")]]))


@router.callback_query(F.data.startswith("pi:dd:"))
async def cb_delete_yes(cb: CallbackQuery) -> None:
    row = await store.get_image(int(cb.data.split(":")[2]))
    if row is None:
        return await cb.answer("Уже удалена")
    await store.delete_image(row["id"])
    await cb.answer("🗑 Удалено")
    await _view(cb, row["game"], row["cat"], 0)


# ---------- добавление: фото сразу с подписью ----------

EXAMPLE = {"person": "28 лет, повар, усы и шрам на щеке", "title": "заброшенная больница",
           "lot": "карманные часы 1890 года, старина", "stage": "2"}
HELP = {"person": "Подпись: возраст, род деятельности, особые приметы через запятую.",
        "title": "Подпись: название.", "lot": "Подпись: название и серия через запятую.",
        "stage": "Подпись: стадия 1, 2 или 3 (1 разруха, 2 середина, 3 отстроено)."}


def _series(game) -> list[str]:
    return game.INFO.get("series", [])


def parse(kind: str, text: str, series: list[str] | None = None) -> tuple[dict | None, str]:
    """Подпись → поля картинки. (None, почему) если не разобрал."""
    import re
    text = (text or "").strip()
    if not text:
        return None, "нет подписи"
    if kind == "stage":
        m = re.search(r"[123]", text)
        return ({"stage": int(m.group(0))}, "") if m else (None, "нужна цифра 1, 2 или 3")
    if kind == "title":
        return {"title": text[:80]}, ""
    parts = [p.strip() for p in re.split(r"[,;\n]", text) if p.strip()]
    if kind == "lot":
        fields = {"title": parts[0][:80], "series": ""}
        for p in parts[1:]:
            hit = next((s for s in series or [] if s.lower()[:5] in p.lower() or p.lower()[:5] in s.lower()), "")
            if hit:
                fields["series"] = hit
            else:
                fields["title"] = (fields["title"] + ", " + p)[:80]
        return fields, "" if fields["series"] else "серию не узнал"
    age, rest = "", []
    for p in parts:
        low = p.lower()
        m = re.search(r"\d{1,3}", low)
        if not age and m and 5 <= int(m.group(0)) <= 110:
            age = m.group(0)
        elif not age and low.startswith(("молод", "юн")):
            age = "young"
        elif not age and low.startswith(("средн", "взросл")):
            age = "mid"
        elif not age and low.startswith(("пожил", "стар")):
            age = "old"
        else:
            rest.append(p)
    if not rest:
        return None, "нет рода деятельности"
    return {"age": age, "job": rest[0][:60], "marks": ", ".join(rest[1:])[:120]}, ""


@router.callback_query(F.data.startswith("pi:a:"))
async def cb_add(cb: CallbackQuery) -> None:
    _, _, key, cat = cb.data.split(":")
    m = play.game(key)
    c = _cat(m, cat) if m else None
    if c is None:
        return await cb.answer()
    _w[cb.from_user.id] = {"game": key, "cat": cat, "kind": c[2], "saved": 0}
    extra = (f"\nСерии: {', '.join(_series(m))}" if c[2] == "lot" else "")
    await _text(cb, f"➕ <b>{c[1]}</b>\n\nПрисылай фото, каждое сразу с подписью снизу. Можно по одному или альбомом, "
                    f"если у каждого фото своя подпись.\n\n{HELP[c[2]]}{extra}\nНапример: <code>{EXAMPLE[c[2]]}</code>",
                kb([[("✅ Готово", f"pi:v:{key}:{cat}:0")]]))


@router.callback_query(F.data.startswith("pi:e:"))
async def cb_edit(cb: CallbackQuery) -> None:
    row = await store.get_image(int(cb.data.split(":")[2]))
    m = play.game(row["game"]) if row else None
    c = _cat(m, row["cat"]) if m else None
    if c is None:
        return await cb.answer()
    await cb.answer()
    _w[cb.from_user.id] = {"game": row["game"], "cat": row["cat"], "kind": c[2], "edit_id": row["id"]}
    await cb.message.answer(f"✏️ Пришли новую подпись одним сообщением.\n{HELP[c[2]]}\nНапример: "
                            f"<code>{EXAMPLE[c[2]]}</code>", parse_mode="HTML",
                            reply_markup=kb([[("Отмена", f"pi:v:{row['game']}:{row['cat']}:0")]]))


def _adding(message: Message) -> bool:
    w = _w.get(message.from_user.id) if message.from_user else None
    return bool(w) and not w.get("edit_id")


def _editing(message: Message) -> bool:
    w = _w.get(message.from_user.id) if message.from_user else None
    return bool(w) and bool(w.get("edit_id"))


@router.message(F.photo, _adding)
async def on_photo(message: Message) -> None:
    w = _w[message.from_user.id]
    m = play.game(w["game"])
    fields, why = parse(w["kind"], message.caption or "", _series(m))
    if fields is None:
        return await message.reply(f"Не сохранил: {why}. {HELP[w['kind']]}\nНапример: <code>{EXAMPLE[w['kind']]}</code>",
                                   parse_mode="HTML")
    await store.add_image(w["game"], w["cat"], message.photo[-1].file_id, **fields)
    w["saved"] = w.get("saved", 0) + 1
    c = _cat(m, w["cat"])
    female = w["cat"] == "women"
    note = f"\n⚠️ {why.capitalize()}, без серии бонуса за набор не будет." if why else ""
    await message.reply(f"✅ Сохранено ({w['saved']}).\n{_card(_row(fields), c[2], female)}{note}", parse_mode="HTML",
                        reply_markup=kb([[("✅ Готово", f"pi:v:{w['game']}:{w['cat']}:0")]]))


def _row(fields: dict) -> dict:
    return {"age": "", "job": "", "marks": "", "title": "", "series": "", "stage": 0, **fields}


@router.message(F.text, _editing)
async def on_edit_text(message: Message) -> None:
    w = _w[message.from_user.id]
    m = play.game(w["game"])
    fields, why = parse(w["kind"], message.text, _series(m))
    if fields is None:
        return await message.answer(f"Не понял: {why}. {HELP[w['kind']]}")
    await store.update_image(w["edit_id"], **fields)
    _w.pop(message.from_user.id, None)
    await message.answer("✅ Описание обновлено", reply_markup=kb([[("🖼 К картинкам", f"pi:v:{w['game']}:{w['cat']}:0")]]))
