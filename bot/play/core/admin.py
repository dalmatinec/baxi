"""Админка игр (/admin → 🎮 Игры): настройки каждой игры и библиотека картинок.

Картинки: игра → раздел → листаешь ◀️ ▶️, ✏️ меняешь описание, 🗑 удаляешь, ➕ добавляешь сколько угодно.
Добавление: шлёшь фото (можно альбомом), бот по очереди спрашивает описание кнопками и текстом:
портреты: возраст кнопкой, род деятельности, особые приметы; места и предметы: название; лоты: название и серия."""

import asyncio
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
_locks: dict[int, asyncio.Lock] = {}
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
    rows.append([("🖼 Картинки", f"pi:c:{i['key']}"), ("📖 Правила", f"pg:r:{i['key']}")])
    rows.append([("⬅️ Игры", "pg:menu")])
    return text, kb(rows)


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
        ages = store.AGES_F if female else store.AGES
        return (f"🎂 Возраст: <b>{ages.get(row['age'], 'не указан')}</b>\n💼 Род деятельности: "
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


# ---------- мастер: добавить или изменить описание ----------

def _series(game) -> list[str]:
    return game.INFO.get("series", [])


async def _ask(bot: Bot, user_id: int) -> None:
    """Следующий вопрос мастера по текущей картинке."""
    w = _w.get(user_id)
    if not w:
        return
    cur = w.get("cur")
    if cur is None:
        if not w["queue"]:
            w["await"] = "photo"
            done = w.pop("saved", 0)
            text = (f"✅ Сохранено картинок: <b>{done}</b>\n\n" if done else "") + \
                   "Пришли ещё фото (можно альбомом) или нажми Готово."
            await bot.send_message(user_id, text, parse_mode="HTML", reply_markup=kb([
                [("✅ Готово", f"pi:v:{w['game']}:{w['cat']}:0")]]))
            return
        cur = w["cur"] = {"file_id": w["queue"].pop(0)}
    kind, game = w["kind"], play.game(w["game"])
    left = f" <i>(в очереди ещё {len(w['queue'])})</i>" if w["queue"] else ""
    if kind == "person":
        if "age" not in cur:
            w["await"] = "btn"
            female = w["cat"] == "women"
            ages = store.AGES_F if female else store.AGES
            await bot.send_photo(user_id, cur["file_id"], caption=f"🎂 Какой возраст?{left}", parse_mode="HTML",
                                 reply_markup=kb([[(v.capitalize(), f"pi:age:{k}") for k, v in ages.items()]]))
        elif "job" not in cur:
            w["await"] = "job"
            await bot.send_message(user_id, "💼 Род деятельности? Напиши одним-двумя словами: повар, бизнесмен, "
                                            "официантка, охранник, студент.")
        else:
            w["await"] = "marks"
            await bot.send_message(user_id, "🔎 Особые приметы? Например: усы, шрам на щеке, очки, рыжие волосы.",
                                   reply_markup=kb([[("Нет примет", "pi:nomarks")]]))
    elif kind == "lot":
        if "title" not in cur:
            w["await"] = "title"
            await bot.send_photo(user_id, cur["file_id"], caption=f"🏷 Как называется предмет? Например: "
                                                                  f"карманные часы 1890 года{left}", parse_mode="HTML")
        else:
            w["await"] = "btn"
            names = _series(game)
            btns = [(s, f"pi:ser:{k}") for k, s in enumerate(names)]
            await bot.send_message(user_id, "📚 Из какой серии? Три вещи одной серии дают бонус в игре.",
                                   reply_markup=kb([btns[k:k + 2] for k in range(0, len(btns), 2)]))
    elif kind == "stage":
        w["await"] = "btn"
        await bot.send_photo(user_id, cur["file_id"], caption=f"🏗 Какая это стадия?{left}", parse_mode="HTML",
                             reply_markup=kb([[("1 разруха", "pi:st:1"), ("2 середина", "pi:st:2")],
                                              [("3 отстроено", "pi:st:3")]]))
    else:
        w["await"] = "title"
        await bot.send_photo(user_id, cur["file_id"], caption=f"🏷 Название? Например: заброшенная больница{left}",
                             parse_mode="HTML")


def _complete(kind: str, cur: dict) -> bool:
    need = {"person": ("age", "job", "marks"), "lot": ("title", "series"), "stage": ("stage",)}.get(kind, ("title",))
    return all(k in cur for k in need)


async def _maybe_save(bot: Bot, user_id: int) -> None:
    w = _w.get(user_id)
    if not w or not w.get("cur") or not _complete(w["kind"], w["cur"]):
        return await _ask(bot, user_id)
    cur = w.pop("cur")
    fields = {k: v for k, v in cur.items() if k != "file_id"}
    if w.get("edit_id"):
        await store.update_image(w["edit_id"], **fields)
        game, cat = w["game"], w["cat"]
        _w.pop(user_id, None)
        await bot.send_message(user_id, "✅ Описание обновлено", reply_markup=kb([
            [("🖼 К картинкам", f"pi:v:{game}:{cat}:0")]]))
        return
    await store.add_image(w["game"], w["cat"], cur["file_id"], **fields)
    w["saved"] = w.get("saved", 0) + 1
    await _ask(bot, user_id)


@router.callback_query(F.data.startswith("pi:a:"))
async def cb_add(cb: CallbackQuery) -> None:
    _, _, key, cat = cb.data.split(":")
    m = play.game(key)
    c = _cat(m, cat) if m else None
    if c is None:
        return await cb.answer()
    _w[cb.from_user.id] = {"game": key, "cat": cat, "kind": c[2], "queue": [], "cur": None, "await": "photo"}
    await _text(cb, f"➕ <b>{c[1]}</b>\n\nПришли фото, можно сразу альбомом до 10 штук. Потом по каждому спрошу: "
                    f"{KIND_HINT[c[2]]}.", kb([[("Отмена", f"pi:v:{key}:{cat}:0")]]))


@router.callback_query(F.data.startswith("pi:e:"))
async def cb_edit(cb: CallbackQuery, bot: Bot) -> None:
    row = await store.get_image(int(cb.data.split(":")[2]))
    m = play.game(row["game"]) if row else None
    c = _cat(m, row["cat"]) if m else None
    if c is None:
        return await cb.answer()
    await cb.answer()
    _w[cb.from_user.id] = {"game": row["game"], "cat": row["cat"], "kind": c[2], "queue": [],
                           "cur": {"file_id": row["file_id"]}, "await": "", "edit_id": row["id"]}
    await _ask(bot, cb.from_user.id)


def _waiting(kind: str):
    async def check(message: Message) -> bool:
        w = _w.get(message.from_user.id) if message.from_user else None
        return bool(w) and (w.get("await") == kind or (kind == "photo" and not w.get("edit_id")))
    return check


@router.message(F.photo, _waiting("photo"))
async def on_photo(message: Message, bot: Bot) -> None:
    uid = message.from_user.id
    lock = _locks.setdefault(uid, asyncio.Lock())
    async with lock:
        w = _w.get(uid)
        if not w:
            return
        w["queue"].append(message.photo[-1].file_id)
        if w.get("cur") is None and w.get("await") == "photo":
            await asyncio.sleep(0.8)   # альбом приходит пачкой: даём долететь остальным фото
            await _ask(bot, uid)


@router.message(F.text, _waiting("job"))
async def on_job(message: Message, bot: Bot) -> None:
    w = _w[message.from_user.id]
    w["cur"]["job"] = message.text.strip()[:60]
    await _maybe_save(bot, message.from_user.id)


@router.message(F.text, _waiting("marks"))
async def on_marks(message: Message, bot: Bot) -> None:
    w = _w[message.from_user.id]
    t = message.text.strip()
    w["cur"]["marks"] = "" if t.lower() in ("нет", "-", "нет примет") else t[:120]
    await _maybe_save(bot, message.from_user.id)


@router.message(F.text, _waiting("title"))
async def on_title(message: Message, bot: Bot) -> None:
    w = _w[message.from_user.id]
    w["cur"]["title"] = message.text.strip()[:80]
    await _maybe_save(bot, message.from_user.id)


@router.callback_query(F.data.startswith(("pi:age:", "pi:ser:", "pi:st:", "pi:nomarks")))
async def cb_wizard_btn(cb: CallbackQuery, bot: Bot) -> None:
    w = _w.get(cb.from_user.id)
    if not w or not w.get("cur"):
        return await cb.answer("Начни заново: ➕ Добавить картинки")
    parts = cb.data.split(":")
    if parts[1] == "age":
        w["cur"]["age"] = parts[2]
    elif parts[1] == "ser":
        names = _series(play.game(w["game"]))
        w["cur"]["series"] = names[int(parts[2])] if int(parts[2]) < len(names) else ""
    elif parts[1] == "st":
        w["cur"]["stage"] = int(parts[2])
    else:
        w["cur"]["marks"] = ""
    await cb.answer("✓")
    try:
        await cb.message.edit_reply_markup(reply_markup=None)
    except Exception:
        pass
    await _maybe_save(bot, cb.from_user.id)
