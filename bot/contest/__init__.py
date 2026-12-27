"""🎁 Конкурсы с призом (например 20 USDT): пост с кнопкой Участвовать, условия проверяются в личке бота
(подписка на канал и чат, запуск бота, сайт открыт как мини-апп), список у владельца, победитель рандомом.

Отдельная папка. Связь с ботом только хуками, каждый в try (папку можно удалить, бот работает):
  db.connect → store.init; handlers/__init__ → dm.router; admin/__init__ → admin.router;
  private /start cn<id> → dm.open_contest; itogi_web.make_app → web.add_routes; __main__ → admin.run_scheduler;
  админка: Реклама → 🎁 Конкурс (cs:menu); сайт: baxi.html?cn=<id> отмечает «Открыть сайт»."""
