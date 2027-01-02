"""🥊 Файтинг BAKSI (тест, только владелец и создатель). Отдельная папка: удалить bot/fight и site/fight, и игры нет.

web.py       /api/fight/me, /api/fight/career, /api/fight/ws (живой бой двух людей: комнаты по коду)
handlers.py  /fight в чате (не в личке) владельцу и создателю: кнопка открыть игру
site/fight/index.html  сама игра: карьера против ботов, бой с другом по коду, звук и музыка
site/fight/chars       бойцы из пакета Fantasy Martial Characters 3 (LuizMelo, CC0), сглажены Scale2x дважды (кадр 400)
Доступ: config.OWNER_IDS и config.CREATOR_IDS (fight.web.allowed). Для всех: поменять allowed."""
