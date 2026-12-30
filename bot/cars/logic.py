"""🚘 Логика машин без Telegram: режим теста, места в гараже, покупка, продажа, главная машина, бонус к работе."""

from bot import config, db
from bot.cars import catalog, store
from bot.economy import catalog as eco
from bot.economy import store as eco_store

PUBLIC_KEY = "cars_public"   # kv: "1" машины и гонки видят все, иначе только владелец бота (проверка перед запуском)
_public: bool | None = None


async def is_public() -> bool:
    global _public
    if _public is None:
        _public = await db.kv_get(PUBLIC_KEY, "") == "1"
    return _public


async def set_public(on: bool) -> None:
    global _public
    _public = on
    await db.kv_set(PUBLIC_KEY, "1" if on else "")


async def allowed(user_id: int) -> bool:
    return user_id in config.OWNER_IDS or await is_public()


RACE_KEY = "race_public"   # kv: "1" гонки для всех (вместе с машинами), иначе гоняет только владелец
_race: bool | None = None


async def race_public() -> bool:
    global _race
    if _race is None:
        _race = await db.kv_get(RACE_KEY, "") == "1"
    return _race


async def set_race_public(on: bool) -> None:
    global _race
    _race = on
    await db.kv_set(RACE_KEY, "1" if on else "")


async def race_allowed(user_id: int) -> bool:
    """🏁 Гонки отдельно от машин: можно открыть машины всем, а гонки оставить себе на проверку."""
    return user_id in config.OWNER_IDS or (await is_public() and await race_public())


def short_name(name: str) -> str:
    """Короткое имя для кнопки: Hyundai Solaris → Solaris, Land Cruiser 300 → Land Cruiser."""
    words = name.split()
    if len(words) > 1 and words[-1].isdigit() and len(name) > 12:
        words = words[:-1]
    short = " ".join(words)
    return words[-1] if len(short) > 12 and len(words) > 1 else short


def slots_for(house_key: str) -> int:
    return catalog.BASE_SLOTS + catalog.HOUSE_SLOTS.get(house_key or "", 0)


async def slots(user_id: int) -> int:
    return slots_for((await eco_store.wallet(user_id))["house"])


def sell_price(paid: int) -> int:
    return paid * catalog.SELL_SHARE // 100


async def buy(user_id: int, key: str) -> str | int:
    """Купить машину. Вернёт id в гараже или причину отказа. Первая машина сразу главная."""
    car = await store.car(key)
    if not car or not car["on_sale"]:
        return "Этой машины нет в продаже"
    mine = await store.garage(user_id)
    if any(c["car"] == key for c in mine):
        return "Такая машина уже есть в гараже"
    if parked(mine) >= await slots(user_id):
        return "🅿️ Нет места в гараже. Продай машину или купи дом побольше"
    if not await eco_store.spend(user_id, car["price"]):
        w = await eco_store.wallet(user_id)
        return f"💸 {car['name']} стоит {eco.money(car['price'])}\nУ тебя: {eco.money(w['coins'])}"
    return await store.add_owned(user_id, key, car["price"], main=not mine)


def parked(cars) -> int:
    """Сколько мест в гараже занято: 💎 свои машины место не занимают."""
    return sum(1 for c in cars if not c["owner_uid"])


async def sell(user_id: int, row_id: int) -> str | int:
    """Продать машину за 70% цены покупки. Главной стала проданная: главной станет самая дорогая из оставшихся."""
    row = await store.owned(row_id)
    if not row or row["user_id"] != user_id:
        return "Этой машины у тебя нет"
    car = await store.car(row["car"])
    if car and car["owner_uid"]:
        return "💎 Свою машину продать нельзя, она навсегда"
    back = sell_price(row["price"])
    await store.remove_owned(row_id)
    await eco_store.add_coins(user_id, back)
    if row["main"]:
        rest = await store.garage(user_id)
        if rest:
            await store.set_main(user_id, rest[0]["id"])
    return back


async def main_car(user_id: int):
    g = await store.garage(user_id)
    return g[0] if g else None


async def work_bonus(user_id: int) -> int:
    """+% к зарплате: лучший бонус среди машин в гараже. Пока машины только у владельца, у остальных 0."""
    if not await allowed(user_id):
        return 0
    return max((c["bonus"] for c in await store.garage(user_id)), default=0)


async def garage_value(user_id: int) -> int:
    return sum(c["price"] for c in await store.garage(user_id))


async def over_slots(user_id: int, house_key: str) -> bool:
    """Продаёт дом или меняет на меньший: машины не влезут в новый гараж."""
    return parked(await store.garage(user_id)) > slots_for(house_key)
