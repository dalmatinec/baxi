from types import SimpleNamespace as B

from bot.services import fitkb


def b(t):
    return B(text=t)


def test_short_text_gets_invisible_tail():
    text, rows = fitkb.fit("Готово", [[b("⬅️ Назад"), b("🚀 Ещё чат")]])
    assert text.startswith("Готово") and text.endswith(fitkb.FILL)
    assert len(rows) == 1 and len(rows[0]) == 2


def test_wide_text_untouched():
    t = "Это достаточно длинная строка текста, шире любых кнопок"
    text, rows = fitkb.fit(t, [[b("Да"), b("Нет")]])
    assert text == t


def test_long_pair_split_into_singles():
    text, rows = fitkb.fit("Меню", [[b("🚀 Запустить в чат сейчас"), b("🖼 Картинки и описание")]])
    assert [len(r) for r in rows] == [1, 1]
    assert fitkb.plain(text, True).replace(fitkb.FILL, "") == "Меню"


def test_html_tags_not_counted():
    t = '<b>Кнопки</b> <a href="https://example.com/very/long/link/here">тут</a>'
    text, _ = fitkb.fit(t, [[b("🔁 Повтор: 2 ч"), b("📤 Разослать сейчас")]])
    assert text != t


def test_blockquote_end():
    text, _ = fitkb.fit("<blockquote>Цитата</blockquote>", [[b("✅ Хорошо"), b("✖️ Отмена")]])
    assert text.endswith(fitkb.FILL)
