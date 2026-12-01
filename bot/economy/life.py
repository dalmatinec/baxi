"""Жизнь без Telegram: пол, свадьба, дети, дома, животные, развод. Цифры: catalog.py (HOUSES, LIFE_PETS).

Дом принадлежит тому, кто купил. Семья живёт в лучшем доме из двух, от него зависит, сколько детей и животных
можно. Дети общие у пары, животные у хозяина (в семье видны все). Развод стирает брак, детей и животных,
дома остаются у покупателей. Предложения (свадьба, ребёнок) живут в памяти 10 минут."""

import random
import time
from dataclasses import dataclass, field

from bot.economy import catalog, store

LOOKS = {"m": "👨", "f": "👩"}


def clean_name(name: str) -> str:
    """Имя ребёнка или животного: до 20 символов, без ссылок, @ и команд. '' если не подходит."""
    name = " ".join((name or "").split())[:20]
    if not name or "http" in name.lower() or "@" in name or name.startswith("/") or "<" in name:
        return ""
    return name


# ---------- семья ----------

@dataclass
class Family:
    me: object
    spouse: object | None
    home: str                       # ключ дома семьи или ''
    kids: list = field(default_factory=list)
    animals: list = field(default_factory=list)

    @property
    def house(self) -> dict | None:
        return catalog.HOUSES.get(self.home)

    @property
    def kids_max(self) -> int:
        return self.house["kids"] if self.house else 0

    @property
    def pets_max(self) -> int:
        return self.house["pets"] if self.house else 0


def best_home(*wallets) -> str:
    keys = [w["house"] for w in wallets if w is not None and w["house"] in catalog.HOUSES]
    return max(keys, key=catalog.HOUSE_ORDER.index) if keys else ""


async def family(user_id: int, name: str = "") -> Family:
    me = await store.wallet(user_id, name)
    spouse = await store.wallet(me["spouse"]) if me["spouse"] else None
    kids = await store.kids_of(user_id) if spouse else []
    animals = await store.animals_of(user_id, me["spouse"])
    return Family(me, spouse, best_home(me, spouse), kids, animals)


def married_word(gender: str, spouse_name: str) -> str:
    if gender == "m":
        return f"Женат на {spouse_name}"
    if gender == "f":
        return f"Замужем за {spouse_name}"
    return f"В браке с {spouse_name}"


def kid_line(k) -> str:
    emoji = "👦" if k["gender"] == "m" else "👧"
    age = catalog.kid_age((time.time() - k["born"]) / 86400)
    return f"{emoji} {k['name'] or 'без имени'} · {age}"


def animal_line(a) -> str:
    info = catalog.LIFE_PETS.get(a["species"], {"emoji": "🐾", "name": "Животное"})
    return f"{info['emoji']} {info['name']} {a['name']}" if a["name"] else f"{info['emoji']} {info['name']}"


async def income_mult(user_id: int) -> float:
    """Особняк в семье: +10% к доходу (сообщения, бонус, работа)."""
    w = await store.wallet(user_id)
    sw = await store.wallet(w["spouse"]) if w["spouse"] else None
    house = catalog.HOUSES.get(best_home(w, sw))
    return 1 + (house["bonus"] / 100 if house else 0)


async def set_gender(user_id: int, gender: str, paid: bool = False) -> str:
    if gender not in LOOKS:
        return "нет такого"
    w = await store.wallet(user_id)
    if w["gender"] and w["gender"] != gender:
        if not paid:
            return f"сменить пол стоит {catalog.money(catalog.GENDER_CHANGE_PRICE)}"
        if not await store.spend(user_id, catalog.GENDER_CHANGE_PRICE):
            return f"не хватает, нужно {catalog.money(catalog.GENDER_CHANGE_PRICE)}"
    await store.update_wallet(user_id, gender=gender)
    return ""


# ---------- предложения: свадьба и ребёнок ----------

@dataclass
class Offer:
    kind: str           # marry / baby
    a: int
    a_name: str
    b: int
    b_name: str
    created: float = field(default_factory=time.time)
    id: int = 0


OFFERS: dict[int, Offer] = {}
_next = 0


def _new_offer(kind: str, a: int, a_name: str, b: int, b_name: str) -> Offer:
    global _next
    for k, o in list(OFFERS.items()):
        if time.time() - o.created > catalog.PROPOSAL_TTL:
            OFFERS.pop(k, None)
    _next += 1
    o = Offer(kind, a, a_name, b, b_name, id=_next)
    OFFERS[o.id] = o
    return o


def offer(offer_id: int) -> Offer | None:
    o = OFFERS.get(offer_id)
    return o if o and time.time() - o.created <= catalog.PROPOSAL_TTL else None


async def propose_marry(a: int, a_name: str, b: int, b_name: str) -> str | Offer:
    if a == b:
        return "на себе жениться нельзя 🙃"
    wa, wb = await store.wallet(a, a_name), await store.wallet(b, b_name)
    if wa["spouse"]:
        return "ты уже в браке. Сначала /divorce"
    if wb["spouse"]:
        return f"{b_name} уже в браке"
    if wa["coins"] < catalog.WEDDING_PRICE:
        return f"свадьба стоит {catalog.money(catalog.WEDDING_PRICE)}, у тебя {catalog.money(wa['coins'])}"
    if any(o.kind == "marry" and o.a == a for o in OFFERS.values() if offer(o.id)):
        return "ты уже сделал предложение, подожди ответа"
    return _new_offer("marry", a, a_name, b, b_name)


async def accept_marry(o: Offer, user_id: int) -> str:
    if user_id != o.b:
        return "это предложение не тебе"
    wa, wb = await store.wallet(o.a), await store.wallet(o.b)
    if wa["spouse"] or wb["spouse"]:
        OFFERS.pop(o.id, None)
        return "кто-то из вас уже в браке"
    if not await store.spend(o.a, catalog.WEDDING_PRICE):
        OFFERS.pop(o.id, None)
        return "у жениха не хватило на свадьбу"
    now = time.time()
    await store.update_wallet(o.a, spouse=o.b, married_at=now)
    await store.update_wallet(o.b, spouse=o.a, married_at=now)
    OFFERS.pop(o.id, None)
    return ""


async def propose_baby(a: int, a_name: str) -> str | Offer:
    fam = await family(a, a_name)
    if not fam.spouse:
        return "дети только в браке: сначала /marry"
    if not fam.house:
        return "детям нужен дом. Купить: /shop → 🏠 Дома"
    if len(fam.kids) >= fam.kids_max:
        return (f"в доме «{fam.house['name']}» места на {fam.kids_max} "
                f"{'ребёнка' if fam.kids_max == 1 else 'детей'}. Нужен дом побольше")
    if any(o.kind == "baby" and a in (o.a, o.b) for o in OFFERS.values() if offer(o.id)):
        return "вы уже решаете про ребёнка, ждём ответа"
    return _new_offer("baby", a, a_name, fam.spouse["user_id"], fam.spouse["name"])


async def accept_baby(o: Offer, user_id: int) -> str | tuple[int, str]:
    """Возвращает (id ребёнка, пол) или причину."""
    if user_id != o.b:
        return "решает вторая половинка"
    fam = await family(o.a)
    OFFERS.pop(o.id, None)
    if not fam.spouse or fam.spouse["user_id"] != o.b:
        return "вы уже не в браке"
    if len(fam.kids) >= fam.kids_max:
        return "в доме уже нет места"
    gender = random.choice("mf")
    return await store.add_kid(o.a, o.b, gender), gender


# ---------- развод ----------

async def divorce(user_id: int) -> dict | str:
    """Стирает брак, детей и животных обоих. Дома остаются тем, кто их купил."""
    fam = await family(user_id)
    if not fam.spouse:
        return "ты не в браке"
    other = fam.spouse["user_id"]
    days = max(1, int((time.time() - fam.me["married_at"]) / 86400) + 1)
    out = {"spouse_id": other, "spouse_name": fam.spouse["name"], "days": days,
           "kids": [k["name"] for k in fam.kids if k["name"]],
           "animals": [a["name"] or catalog.LIFE_PETS.get(a["species"], {}).get("name", "") for a in fam.animals]}
    await store.delete_kids(user_id, other)
    await store.delete_animals(user_id, other)
    await store.update_wallet(user_id, spouse=0, married_at=0)
    await store.update_wallet(other, spouse=0, married_at=0)
    return out


# ---------- дома ----------

async def buy_house(user_id: int, key: str) -> str | int:
    """Покупка дома. Старый свой дом продаётся за 70% автоматически. Возвращает вернувшуюся за старый сумму."""
    house = catalog.HOUSES.get(key)
    if not house:
        return "такого дома нет"
    w = await store.wallet(user_id)
    old = w["house"]
    if old and catalog.HOUSE_ORDER.index(old) >= catalog.HOUSE_ORDER.index(key):
        return "у тебя уже такой дом или лучше"
    back = catalog.sell_price(w["house_price"]) if old else 0
    if w["coins"] + back < house["price"]:
        return f"не хватает: нужно {catalog.money(house['price'])}" + (f", за старый дом вернётся {catalog.money(back)}"
                                                                      if back else "")
    if back:
        await store.add_coins(user_id, back)
    if not await store.spend(user_id, house["price"]):
        if back:
            await store.add_coins(user_id, -back)
        return "не хватает денег"
    await store.update_wallet(user_id, house=key, house_price=house["price"])
    return back


async def sell_house(user_id: int) -> str | int:
    w = await store.wallet(user_id)
    if not w["house"]:
        return "у тебя нет своего дома"
    sw = await store.wallet(w["spouse"]) if w["spouse"] else None
    rest = catalog.HOUSES.get(best_home(sw)) if sw else None
    kids = len(await store.kids_of(user_id)) if sw else 0
    animals = len(await store.animals_of(user_id, w["spouse"]))
    if kids > (rest["kids"] if rest else 0) or animals > (rest["pets"] if rest else 0):
        return "нельзя: детям или животным будет негде жить. Сначала купи дом побольше"
    back = catalog.sell_price(w["house_price"])
    await store.update_wallet(user_id, house="", house_price=0)
    await store.add_coins(user_id, back)
    return back


# ---------- животные ----------

async def buy_animal(user_id: int, species: str) -> str | int:
    """Возвращает id животного (имя пишут следом) или причину."""
    info = catalog.LIFE_PETS.get(species)
    if not info:
        return "такого животного нет"
    fam = await family(user_id)
    if not fam.house:
        return "животным нужен дом. Купить: 🏠 Дома"
    if fam.house["tier"] < info["tier"]:
        need = next(h["name"] for h in catalog.HOUSES.values() if h["tier"] >= info["tier"])
        return f"{info['name']} в доме «{fam.house['name']}» не поместится, нужен дом от «{need}»"
    if len(fam.animals) >= fam.pets_max:
        return f"в доме «{fam.house['name']}» места на {fam.pets_max} животн. Нужен дом побольше"
    discount = catalog.perks_for(fam.me["level"])["food"]
    price = info["price"] * (100 - discount) // 100
    if not await store.spend(user_id, price):
        return f"не хватает: {info['name']} стоит {catalog.money(price)}"
    return await store.add_animal(user_id, species, "", price)


async def sell_animal(user_id: int, animal_id: int) -> str | int:
    a = await store.animal(animal_id)
    if not a or a["owner_id"] != user_id:
        return "это не твоё животное"
    back = catalog.sell_price(a["price"])
    await store.delete_animal(animal_id)
    await store.add_coins(user_id, back)
    return back


# ---------- переход со старых питомцев и x15 (один раз) ----------

async def migrate() -> list[tuple[int, int, str]]:
    """Умножает все балансы на 15 и возвращает деньги за старых питомцев и примерно за их корм.
    Возвращает [(user_id, сколько вернули, кличка)], чтобы написать людям в личку. Повторно не срабатывает."""
    from bot import db
    from bot.db import conn
    if await db.kv_get("life_migrated") == "1":
        return []
    await db.kv_set("life_migrated", "1")   # сначала флаг: даже если упадём посередине, второй раз не умножим
    await conn().execute("UPDATE eco_users SET coins = coins * 15, earned = earned * 15")
    out = []
    for pet in await store.all_pets():
        info = catalog.OLD_PETS.get(pet["species"])
        if not info:
            continue
        name, emoji, food_price, food_xp = info["food"]
        food = min(int(pet["xp"] * food_price / max(1, food_xp)), info["price"] * 3)   # примерно сколько ушло на корм
        refund = (info["price"] + food) * 15
        await conn().execute("UPDATE eco_users SET coins = coins + ? WHERE user_id = ?", (refund, pet["user_id"]))
        out.append((pet["user_id"], refund, pet["name"] or info["name"]))
    await conn().execute("DELETE FROM eco_pets")
    for key, (coins, *_) in catalog.COIN_PACKS.items():   # названия пакетов в магазине звёзд
        await conn().execute("UPDATE shop_items SET title = ? WHERE key = ?", (f"💵 {catalog.num(coins)}", key))
    await conn().commit()
    # свои тексты владельца с 🪙 тоже переводим на 💵
    from bot.services import texts
    for key in texts.TEXTS:
        own = await db.kv_get(key)
        if own and "🪙" in own:
            await db.kv_set(key, own.replace("🪙", catalog.CUR))
    return out
