"""🥊 Файтинг BAKSI (для всех с 02.01.2027). Отдельная папка: удалить bot/fight и site/fight, и игры нет.

web.py       /api/fight/me, /api/fight/career, /api/fight/ws (живой бой двух людей: комнаты по коду)
handlers.py  /fight в чате (не в личке): кнопка открыть игру
site/fight/index.html  сама игра: карьера против ботов, бой с другом по коду, звук и музыка
site/fight/chars       бойцы из пакета Fantasy Martial Characters 3 (LuizMelo, CC0), сглажены Scale2x дважды (кадр 400)
Доступ: fight.web.allowed (сейчас все, кроме Нелли). Вернуть тест: OWNER_IDS и CREATOR_IDS."""
