"""📖 Команды админов по разделам: игры, муты и баны, белый список и пересылки, триггеры, долги и топы.
Открывается кнопкой из /games и из /baksi → 👮 Админам. Сообщение меняется на месте, кнопки только для админов.
Каждая команда показана по-русски и через слэш."""

from aiogram import Bot, F, Router
from aiogram.types import CallbackQuery, InlineKeyboardButton, InlineKeyboardMarkup

from bot.guard.moderation import rights

router = Router(name="moderation-help")

WHO = "Кого: ответом на сообщение, @юзер или ID"
SECTIONS = {
    "games": ("🎮 Игры", "🎮 <b>Игры с записью</b>\n\n"
              "Запускают админы с правом закреплять и удалять\n"
              "/games: выбор игры кнопками\n"
              "/rulls: рулетка · /closerulls: закрыть запись\n"
              "/shoots: перестрелка · /closeshoots: закрыть запись\n"
              "/sports: спортивный список парами · /closesports: закрыть\n"
              "Запуск ответом на сообщение: список придёт ответом на него\n"
              "Запись: кнопка под списком, свой @username или просто @. Топы могут 2 раза\n\n"
              "/open: открыть запись снова, пока игра не пошла\n"
              "<b>рандом 6</b> · /rand 6: число от 1 до 6. В рулетке просто номер, победителя объявлю, когда "
              "завершите игру. В перестрелке стрелок пишет номер цели или жмёт Наугад, на ход 1 минута\n"
              "/stopgame: завершить игру"),
    "mute": ("🔇 Муты и баны", "🔇 <b>Муты и баны</b>\n\n" + WHO + "\nСрок: 30м 2ч 3д 1н или 30m 2h 3d 1w\n\n"
             "<b>мут 2ч флуд</b> · /mute 2h флуд\n"
             "<b>размут</b> · /unmute\n"
             "<b>пред реклама</b> · /warn реклама: на 3-м преде мут на 24 ч\n"
             "<b>снять пред</b> · /unwarn\n"
             "<b>преды</b> · /warns: список предупреждений\n"
             "<b>бан 7д спам</b> · /ban 7d спам\n"
             "<b>разбан</b> · /unban: работает и для тех, кто уже вышел\n"
             "<b>кик</b> · /kick: выгнать без бана\n"
             "<b>дел</b> · /del: удалить сообщение, на которое ответил\n"
             "<b>пин</b>, <b>пин тихо</b> · /pin, <b>анпин</b> · /unpin\n\n"
             "Без срока: мут на 1 ч, бан навсегда. Под ответом бота кнопка отмены"),
    "wl": ("📋 Белый список", "📋 <b>Белый список и пересылки</b>\n\n" + WHO + "\n\n"
           "/wl: в белый список, автозащита его не трогает\n"
           "/unwl: убрать · /wls: список\n\n"
           "<b>+пересылка</b> · /wlist: разрешить пересылать\n"
           "<b>-пересылка</b> · /dlist: забрать разрешение\n"
           "<b>пересылки</b> · /fwds: кому можно\n\n"
           "/attack: режим атаки, новых сразу удаляю · /attack off: выключить\n"
           "Что включено в защите: /settings в личке → чат → 👮 Модерация"),
    "trig": ("📝 Триггеры", "📝 <b>Триггеры</b>\n\n"
             "<b>+т прайс</b> · /addt прайс: ответом на сообщение, которое станет ответом на слово\n"
             "Пересланный пост придёт пересылкой, с видео и кнопками. Обычное сообщение придёт копией\n"
             "<b>-т прайс</b> · /delt прайс: удалить\n"
             "<b>триггеры</b> · /triggers: список"),
    "debt": ("💸 Долги и топы", "💸 <b>Долги и топы</b>\n\n" + WHO + "\n\n"
             "<b>+долг текст</b> · /dolg текст: записать долг, текст любой, как напишешь. Дату поставлю сам\n"
             "<b>-долг</b> · /deldolg: закрыть\n"
             "<b>долги</b> · /dolgs: карточка должников\n\n"
             "<b>+топ</b> · /addtop: выдать статус Топ\n"
             "<b>-топ</b> · /deltop: забрать\n"
             "<b>топы</b> · /tops: список. Топы записываются в игры 2 раза"),
    "call": ("📣 Зазывала", "📣 <b>Зазывала и права</b>\n\n"
             "<b>зов текст</b> · /call текст: отметить тех, кто недавно писал, твоим текстом с премиум-эмодзи\n"
             "<b>зов всех текст</b> · /callall текст: всех, кого я видел в чате\n"
             "<b>стоп</b> · /stop: остановить\n"
             "<b>анрег</b> · /unreg: меня не отмечать 12 часов (может каждый)\n\n"
             "<b>+админ подпись</b> · /addadmin подпись: выдать права (ответом, @юзер или ID), права выбираются кнопками\n"
             "<b>-админ</b> · /deladmin: забрать все права\n"
             "<b>+тег Король</b> · /tag Король: сразу цветная плашка админа с тегом, без прав\n"
             "<b>-тег</b> · /untag: убрать тег"),
    "other": ("ℹ️ Другое", "ℹ️ <b>Другое</b>\n\n"
              "/fc: счётчик сообщений чата\n/chat: права бота в чате\n/id: ID человека (ответом) или свой\n"
              "/ping: жив ли бот\n/settings: все настройки, в личке"),
}
MENU = "📖 <b>Команды админов</b>\n\nКаждая команда работает и по-русски, и через слэш. Выбери раздел."


# откуда открыли справку, туда и «Назад»: bx: /baksi в чате, dm: главное меню лички
BACK = {"bx": ("⬅️ Разделы", "bx:home"), "dm": ("⬅️ В меню", "sc:start")}


def menu_kb(ctx: str = "") -> InlineKeyboardMarkup:
    keys = list(SECTIONS)
    rows = [[InlineKeyboardButton(text=SECTIONS[k][0], callback_data=f"mh:{k}:{ctx}") for k in keys[i:i + 2]]
            for i in range(0, len(keys), 2)]
    if ctx in BACK:
        rows.append([InlineKeyboardButton(text=BACK[ctx][0], callback_data=BACK[ctx][1])])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def screen(key: str, ctx: str = "") -> tuple[str, InlineKeyboardMarkup]:
    if key in SECTIONS:
        back = InlineKeyboardButton(text="⬅️ Назад", callback_data=f"mh:menu:{ctx}")
        return SECTIONS[key][1], InlineKeyboardMarkup(inline_keyboard=[[back]])
    return MENU, menu_kb(ctx)


async def edit_in_place(msg, text: str, markup: InlineKeyboardMarkup) -> None:
    """Всегда правим то же сообщение, новых не шлём. У сообщения с картинкой меняем подпись."""
    try:
        if msg.photo or msg.video or msg.animation:
            await msg.edit_caption(caption=text, parse_mode="HTML", reply_markup=markup)
        else:
            await msg.edit_text(text, parse_mode="HTML", reply_markup=markup)
    except Exception:
        pass


@router.callback_query(F.data.startswith("mh:"))
async def on_help(cb: CallbackQuery, bot: Bot) -> None:
    msg = cb.message
    if msg is None:
        return await cb.answer()
    if msg.chat.type != "private" and not await rights.user_can(bot, msg.chat.id, cb.from_user.id, None):
        return await cb.answer("Только для администраторов", show_alert=True)
    parts = cb.data.split(":")
    key, ctx = parts[1], (parts[2] if len(parts) > 2 else "")
    await cb.answer()
    text, markup = screen(key, ctx)
    await edit_in_place(msg, text, markup)
