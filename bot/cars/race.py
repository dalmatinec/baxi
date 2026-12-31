"""🏁 Гонка без Telegram: трасса, тактика, расчёт заезда. Одна и та же модель для чата и для веб-игры.

Как считаем (чтобы дорогая машина не выигрывала всегда):
- у трассы своя важная характеристика (catalog.TRACKS), от машины зависит не больше ±11% скорости;
- тактика: 🚀 рывок (быстрее первый круг), ⚖️ ровно (почти без ошибок), 🔥 финиш (быстрее последний круг);
  рывок бьёт ровно, ровно бьёт финиш, финиш бьёт рывок: кто угадал против соперника, чуть быстрее;
- на каждом круге случайность и шанс ошибки (вылет в повороте, +2,5 сек);
- кто ехал в веб-игре, у того вместо расчёта его настоящее время (проверенное сервером, web.py)."""

import random
from dataclasses import dataclass, field

from bot.cars import catalog

LAPS = 3
LAP_BASE = 20.0          # секунд на круг у средней машины
CAR_SPREAD = 0.012       # за каждую единицу характеристики выше средней: +1,2% скорости
NOISE = 0.06             # случайность круга: удача решает примерно как машина
CRASH = {"rush": 0.08, "even": 0.02, "finish": 0.08, "": 0.06}
CRASH_LOSS = 2.5
TACTIC_LAP = {"rush": (0.94, 1.0, 1.03), "finish": (1.03, 1.0, 0.94), "even": (0.99, 0.99, 0.99), "": (1.0, 1.0, 1.0)}
BEATS = {"rush": "even", "even": "finish", "finish": "rush"}
TACTICS = {"rush": ("🚀", "Рывок", "сильный старт"), "even": ("⚖️", "Ровно", "без ошибок"),
           "finish": ("🔥", "Финиш", "нитро в конце")}
UNDERDOG_XP = 50
CRASH_LINES = ["{n} вылетел в повороте!", "{n} не вписался и потерял время", "{n} поймал бордюр", "{n} развернуло на луже"]
PASS_LINES = ["{a} обгоняет {b}!", "{a} проходит {b} по внешке", "{a} обошёл {b} на прямой"]


@dataclass
class Racer:
    uid: int
    name: str
    car: dict                      # строка каталога: name, emoji, price, acc, spd, hand, dirt
    tactic: str = ""
    web_time: float | None = None  # время из веб-игры, секунд (уже проверено)
    fixed: list[float] | None = None   # круги автопилота, заранее посчитанные для веб-игры (соперник в игре едет так же)
    laps: list[float] = field(default_factory=list)
    crashes: list[int] = field(default_factory=list)

    @property
    def total(self) -> float:
        return self.web_time if self.web_time is not None else sum(self.laps)


def performance(car: dict, track: str) -> float:
    """Насколько машина хороша на этой трассе, от 1 до 10."""
    w = catalog.TRACKS[track]["w"]
    total = sum(w.values()) or 1
    return sum(car[k] * v for k, v in w.items()) / total


def speed(car: dict, track: str) -> float:
    return 1 + (performance(car, track) - 5.5) * CAR_SPREAD


def pick_track(rng: random.Random | None = None) -> str:
    return (rng or random).choice(list(catalog.TRACKS))


def simulate(racers: list[Racer], track: str, rng: random.Random | None = None) -> list[Racer]:
    """Посчитать круги всем, кто без веб-игры. Вернёт гонщиков по местам (первый: победитель)."""
    rng = rng or random.Random()
    for r in racers:
        if r.web_time is not None:
            r.laps = [r.web_time / LAPS] * LAPS
            continue
        if r.fixed:   # уже показали его в веб-игре: едет ровно так же
            r.laps = list(r.fixed)
            continue
        _auto(r, racers, track, rng)
    return sorted(racers, key=lambda x: x.total)


def fix_ghosts(racers: list[Racer], track: str, skip: set[int], rng: random.Random | None = None) -> dict[int, list[float]]:
    """Перед веб-игрой: круги автопилота для тех, кто не едет в игре сам. В чате они потом едут ровно так же."""
    rng = rng or random.Random()
    out = {}
    for r in racers:
        if r.web_time is not None or r.uid in skip:
            continue
        if not r.fixed:
            _auto(r, racers, track, rng)
            r.fixed = list(r.laps)
        out[r.uid] = r.fixed
    return out


def _auto(r: Racer, racers: list[Racer], track: str, rng: random.Random) -> None:
    sp = speed(r.car, track)
    rps = 1.0
    for o in racers:
        if o is r or not r.tactic or not o.tactic:
            continue
        if BEATS.get(r.tactic) == o.tactic:
            rps *= 0.99
        elif BEATS.get(o.tactic) == r.tactic:
            rps *= 1.01
    r.laps, r.crashes = [], []
    for lap in range(LAPS):
        t = LAP_BASE / sp * rng.gauss(1, NOISE) * TACTIC_LAP.get(r.tactic, TACTIC_LAP[""])[lap] * rps
        if rng.random() < CRASH.get(r.tactic, CRASH[""]):
            t += CRASH_LOSS
            r.crashes.append(lap)
        r.laps.append(round(t, 2))


def checkpoints(racers: list[Racer], parts: int = 2):
    """Кадры заезда для чата: после каждой половины круга кто сколько проехал (0..1) и что случилось.
    Вернёт список (круг, {uid: доля}, событие)."""
    frames = []
    steps = LAPS * parts
    prev_order: list[int] = []
    for s in range(1, steps + 1):
        lap = (s - 1) // parts
        frac_lap = ((s - 1) % parts + 1) / parts
        times = {r.uid: sum(r.laps[:lap]) + r.laps[lap] * frac_lap for r in racers}
        lead = min(times.values())
        prog = {uid: min(1.0, s / steps * lead / t) for uid, t in times.items()}
        order = sorted(times, key=times.get)
        event = ""
        names = {r.uid: r.name for r in racers}
        crashed = [r for r in racers if lap in r.crashes and (s - 1) % parts == parts - 1]
        if crashed:
            event = random.choice(CRASH_LINES).format(n=crashed[0].name)
        elif prev_order and order[0] != prev_order[0]:
            event = random.choice(PASS_LINES).format(a=names[order[0]], b=names[prev_order[0]])
        prev_order = order
        frames.append((lap + 1, prog, event))
    return frames


def underdog(winner: Racer, racers: list[Racer]) -> bool:
    """Победил на машине дешевле хотя бы одного соперника."""
    return any(r.car["price"] > winner.car["price"] for r in racers if r is not winner)


def finish_line(winner: Racer, racers: list[Racer]) -> str:
    """Короткая фраза под победителем: кого обогнал."""
    beaten = [r for r in racers if r is not winner]
    if not beaten:
        return ""
    best = max(beaten, key=lambda r: r.car["price"])
    if best.car["price"] > winner.car["price"]:
        return f"{winner.car['emoji']} {winner.car['name']} обогнал {best.car['name']}"
    second = sorted(beaten, key=lambda r: r.total)[0]
    gap = second.total - winner.total
    return f"Отрыв {gap:.1f} сек от {second.name}"
