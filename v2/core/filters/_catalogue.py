"""The holiday catalogue the operator picks holidays from (Spec 3, Holiday calendar).

What: every holiday of the open-source holidays library (MIT, offline): about 250 countries, the stock markets it
knows, and the religious calendars of _faiths (Christian, Catholic, Orthodox, Jewish, Islamic, Hindu, Sikh, Jain,
Buddhist, Chinese lunar); plus EXTRAS, a short list of well-known days the library lacks.
Why: holidays from any country or religion, found by search, with the right date every year: the fourth Thursday of
November, Easter, and lunar calendars (Eid, Hanukkah, Diwali, Lunar New Year) all move.
Outcome: each holiday has a stable key "<calendar>:<name>" ("US:Thanksgiving Day", "Jewish:Hanukkah"); day(key, year)
looks that name up in the library for that year. Old keys of the first hand-written catalogue ("thanksgiving_us")
still work through ALIASES. Nothing here contacts the network.
"""
from __future__ import annotations

import calendar as months
import re
from collections.abc import Callable
from datetime import date, timedelta
from functools import cache, lru_cache
from typing import Any

import holidays
from holidays import registry

from core.filters._faiths import FAITHS

# --- Calendars -------------------------------------------------------------------------------

KIND_ORDER = {"world": 0, "religion": 1, "country": 2, "market": 3}
WORLD = "World"
WORLD_NAME = "Everywhere"

# Country names come from the library's class names ("UnitedStates" -> "United States"); these read better by hand.
COUNTRY_NAMES = {"AX": "Åland Islands", "BL": "Saint Barthélemy", "CI": "Côte d'Ivoire", "CW": "Curaçao",
                 "CD": "DR Congo", "GW": "Guinea-Bissau", "RE": "Réunion", "ST": "São Tomé and Príncipe",
                 "SY": "Syria", "TL": "Timor-Leste", "CC": "Cocos (Keeling) Islands"}
MARKET_NAMES = {"XNYS": "New York Stock Exchange", "SIFMA": "SIFMA (US bond markets)", "IFEU": "ICE Futures Europe",
                "XNAS": "Nasdaq", "XECB": "European Central Bank", "XFED": "Federal Reserve (US)",
                "XETR": "Frankfurt Stock Exchange (Xetra)", "XSTC": "Ho Chi Minh City Stock Exchange",
                "XBOG": "Colombia Stock Exchange", "BVMF": "B3 (Brazil)", "ENX": "Euronext"}
SMALL_WORDS = {"And", "Of", "The", "Da", "De", "Y", "Di"}


def _words(camel_or_snake: str) -> str:
    """"AntiguaAndBarbuda" or "antigua_and_barbuda" -> "Antigua and Barbuda"."""
    text = camel_or_snake.replace("_", " ")
    text = re.sub(r"(?<=[a-z])(?=[A-Z])", " ", text) if " " not in text else text.title()
    parts = text.split()
    return " ".join(w.lower() if i and w in SMALL_WORDS else w for i, w in enumerate(parts))


RELIGION_WORDS = {
    "Christian": "christianity church", "Catholic": "christian roman catholicism church",
    "Orthodox": "christian eastern orthodoxy church julian", "Jewish": "hebrew judaism jews",
    "Islamic": "muslim islam hijri", "Hindu": "hinduism indian", "Sikh": "sikhism", "Jain": "jainism",
    "Buddhist": "buddhism", "Chinese": "lunar calendar chinese new year traditional",
}
"""Other words a search for a religion may use ("Hebrew" finds the Jewish calendar)."""


@cache
def calendars() -> dict[str, dict[str, Any]]:
    """Every calendar: code -> {code, name, kind, make(year) -> the library's holidays of that year, or None}."""
    out: dict[str, dict[str, Any]] = {WORLD: {"code": WORLD, "name": WORLD_NAME, "kind": "world", "make": None}}
    for faith, cls in FAITHS.items():
        out[faith] = {"code": faith, "name": faith, "kind": "religion", "make": cls}
    for cls_name, code, *_ in registry.COUNTRIES.values():
        out[code] = {"code": code, "name": COUNTRY_NAMES.get(code, _words(cls_name)), "kind": "country",
                     "make": lambda years, categories=None, c=code, **kw: holidays.country_holidays(
                         c, years=years, categories=categories, **kw)}
    for module, (_cls, code, *_) in registry.FINANCIAL.items():
        out[code] = {"code": code, "name": MARKET_NAMES.get(code, _words(module)), "kind": "market",
                     "make": lambda years, categories=None, c=code, **kw: holidays.financial_holidays(
                         c, years=years, categories=categories, **kw)}
    return out


def _entity(cal: dict[str, Any]) -> Any:
    return cal["make"](years=[])


def _language(entity: Any) -> str | None:
    langs = entity.supported_languages or ()
    return "en_US" if "en_US" in langs else "en_GB" if "en_GB" in langs else entity.default_language


ESTIMATED = re.compile(r"\s*\*?\s*\((?:observed, )?\*?estimated\)$", re.IGNORECASE)
SKIP = re.compile(r"substitut|^day off\b|bridge", re.IGNORECASE)


def clean(name: str) -> str:
    """A library name without "(estimated)", which the library adds to lunar dates it has not confirmed."""
    return ESTIMATED.sub("", name).strip()


def _library_names(code: str, years: Any, categories: tuple[str, ...] | None) -> dict[str, list[date]]:
    """name -> its dates, from the library, for some years (no observed days, English names)."""
    cal = calendars()[code]
    entity = _entity(cal)
    try:
        h = cal["make"](years=years, categories=categories or entity.supported_categories, observed=False,
                        language=_language(entity))
    except (ValueError, TypeError, AttributeError, NotImplementedError):    # a year outside a lunar table
        return {}
    out: dict[str, list[date]] = {}
    for d in sorted(h):
        for n in h.get_list(d):
            out.setdefault(clean(n), []).append(d)
    return out


@lru_cache(maxsize=4096)
def year_names(code: str, year: int) -> dict[str, tuple[date, ...]]:
    """Every holiday of one calendar in one year, by name."""
    if code == WORLD or code not in calendars():
        return {}
    return {n: tuple(ds) for n, ds in _library_names(code, [year], None).items()}


# --- Extras: well-known days the library lacks -----------------------------------------------
# Not from the holidays library: our own rules, for days a photographer cares about that the library leaves out
# (it lists days off work). An extra is dropped if the library ever gains a holiday of the same name there.

def nth_weekday(y: int, month: int, weekday: int, n: int) -> date:
    """The n-th weekday (Monday 0) of a month; n = -1 is the last one."""
    if n < 0:
        d = date(y, month, months.monthrange(y, month)[1])
        return d - timedelta(days=(d.weekday() - weekday) % 7)
    d = date(y, month, 1)
    return d + timedelta(days=(weekday - d.weekday()) % 7, weeks=n - 1)


def _fixed(month: int, day: int) -> Callable[[int], date]:
    return lambda y: date(y, month, day)


def _nth(month: int, weekday: int, n: int) -> Callable[[int], date]:
    return lambda y: nth_weekday(y, month, weekday, n)


def _mothering_sunday(y: int) -> date | None:
    easter = year_names("Christian", y).get("Easter")
    return easter[0] - timedelta(days=21) if easter else None


def _super_bowl(y: int) -> date | None:
    """Super Bowl Sunday: second Sunday of February since 2022, first since 2004; before that usually the last
    Sunday of January (an approximation; the first was played in 1967)."""
    if y < 1967:
        return None
    if y >= 2022:
        return nth_weekday(y, 2, 6, 2)
    return nth_weekday(y, 2, 6, 1) if y >= 2004 or y == 2002 else nth_weekday(y, 1, 6, -1)


SUN = 6
EXTRAS: dict[str, tuple[str, Callable[[int], date | None]]] = {
    # key: (category, rule). Everywhere:
    "World:New Year": ("public", _fixed(1, 1)),
    "World:New Year's Eve": ("public", _fixed(12, 31)),
    "World:Valentine's Day": ("optional", _fixed(2, 14)),
    "World:International Women's Day": ("optional", _fixed(3, 8)),
    "World:April Fools' Day": ("optional", _fixed(4, 1)),
    "World:Earth Day": ("optional", _fixed(4, 22)),
    "World:Halloween": ("optional", _fixed(10, 31)),
    # Countries:
    "US:Super Bowl Sunday": ("optional", _super_bowl),
    "CA:Mother's Day": ("optional", _nth(5, SUN, 2)),
    "CA:Father's Day": ("optional", _nth(6, SUN, 3)),
    "CA:Saint Patrick's Day": ("optional", _fixed(3, 17)),
    "GB:Mothering Sunday": ("optional", _mothering_sunday),
    "GB:Father's Day": ("optional", _nth(6, SUN, 3)),
    "GB:Saint Patrick's Day": ("optional", _fixed(3, 17)),
    "GB:Bonfire Night": ("optional", _fixed(11, 5)),
    "IE:Mother's Day": ("optional", _mothering_sunday),
    "IE:Father's Day": ("optional", _nth(6, SUN, 3)),
    "AU:Mother's Day": ("optional", _nth(5, SUN, 2)),
    "AU:Father's Day": ("optional", _nth(9, SUN, 1)),
    "AU:Saint Patrick's Day": ("optional", _fixed(3, 17)),
    "NZ:Mother's Day": ("optional", _nth(5, SUN, 2)),
    "NZ:Father's Day": ("optional", _nth(9, SUN, 1)),
    "NZ:Saint Patrick's Day": ("optional", _fixed(3, 17)),
    "DE:Mother's Day": ("optional", _nth(5, SUN, 2)),
}


# --- Old keys --------------------------------------------------------------------------------

ALIASES = {
    "christmas": "Christian:Christmas", "new_year": "World:New Year", "easter": "Christian:Easter",
    "good_friday": "Christian:Good Friday", "ash_wednesday": "Christian:Ash Wednesday",
    "carnival": "Christian:Carnival", "ascension": "Christian:Ascension Day", "pentecost": "Christian:Pentecost",
    "orthodox_easter": "Orthodox:Orthodox Easter", "epiphany": "Christian:Epiphany",
    "all_saints": "Catholic:All Saints' Day", "assumption": "Catholic:Assumption of Mary",
    "valentines": "World:Valentine's Day", "halloween": "World:Halloween",
    "thanksgiving_us": "US:Thanksgiving Day", "independence_day_us": "US:Independence Day",
    "memorial_day_us": "US:Memorial Day", "labor_day_us": "US:Labor Day", "mothers_day_us": "US:Mother's Day",
    "fathers_day_us": "US:Father's Day", "thanksgiving_ca": "CA:Thanksgiving Day", "canada_day": "CA:Canada Day",
    "mothering_sunday_gb": "GB:Mothering Sunday", "bonfire_night_gb": "GB:Bonfire Night",
    "st_patricks_ie": "IE:Saint Patrick's Day", "midsommar_se": "SE:Midsummer Eve",
    "bastille_day_fr": "FR:National Day", "kings_day_nl": "NL:King's Day", "german_unity_de": "DE:German Unity Day",
    "ferragosto_it": "IT:Assumption Of Mary Day", "festa_della_repubblica_it": "IT:Republic Day",
    "australia_day": "AU:Australia Day", "anzac_day": "AU:ANZAC Day",
}
"""The first hand-written catalogue's keys -> today's, so calendars made with them keep working."""


def resolve(key: Any) -> str | None:
    """Today's key for a key (an old one included), or None when the catalogue has no such holiday."""
    if not isinstance(key, str):
        return None
    key = ALIASES.get(key, key)
    return key if key in catalogue() else None


# --- Default windows -------------------------------------------------------------------------

WINDOWS: dict[str, tuple[int, int, str | None]] = {
    "Christian:Christmas": (1, 1, None), "World:New Year": (1, 0, "18:00"), "Christian:Easter": (2, 1, None),
    "Orthodox:Orthodox Easter": (2, 1, None), "US:Thanksgiving Day": (0, 3, None), "SE:Midsummer Eve": (0, 1, None),
    "CA:Thanksgiving Day": (2, 0, None), "US:Memorial Day": (2, 0, None), "US:Labor Day": (2, 0, None),
    "Jewish:Hanukkah": (0, 7, None), "Jewish:Passover": (0, 7, None), "Jewish:Sukkot": (0, 6, None),
    "Islamic:Eid al-Fitr": (0, 2, None), "Islamic:Eid al-Adha": (0, 3, None), "Christian:Pentecost": (0, 1, None),
    "World:New Year's Eve": (0, 0, "18:00"), "Chinese:Lunar New Year": (1, 2, None),
}
"""(days before, days after, start time) of holidays whose window is more than the day itself (Spec 3's table)."""
NAME_WINDOWS: dict[str, tuple[int, int, str | None]] = {
    "Christmas Day": (1, 1, None), "Christmas": (1, 1, None), "Easter Sunday": (2, 1, None),
    "New Year's Day": (1, 0, "18:00"), "Thanksgiving Day": (0, 3, None),
}
"""The same, by name, for any country: a country's Christmas Day is 24 to 26 December too."""


def default_window(key: str) -> tuple[int, int, str | None]:
    if key in WINDOWS:
        return WINDOWS[key]
    name = key.split(":", 1)[1]
    if name in NAME_WINDOWS:
        return NAME_WINDOWS[name]
    # A holiday the library lists on several days in a row (Saudi Arabia's four days of Eid) covers them all.
    this_year = date.today().year
    first = day(key, this_year)
    if first is None:
        return 0, 0, None
    dates = set(year_names(key.split(":", 1)[0], this_year).get(name, ()))
    run = 0
    while first + timedelta(days=run + 1) in dates:
        run += 1
    return 0, min(run, 60), None


# --- The catalogue ---------------------------------------------------------------------------

CATEGORY = {"public": "public", "optional": "optional", "unofficial": "optional"}
RELIGIOUS = {"catholic": "Catholic", "christian": "Christian", "orthodox": "Orthodox", "hebrew": "Jewish",
             "islamic": "Islamic", "hindu": "Hindu", "armenian": "Orthodox", "protestant": "Christian"}
NAME_RELIGION = [
    ("Orthodox", r"orthodox"),
    ("Islamic", r"\beid\b|islamic|ramadan|prophet|mawlid|ashura|arafah|hijri|isra|laylat|muharram|hari raya"),
    ("Jewish", r"hanukkah|pesach|passover|rosh hashanah|yom kippur|sukkot|shavuot|purim|simchat|lag baomer|tisha"),
    ("Hindu", r"diwali|deepavali|\bholi\b|dussehra|navratri|janmashtami|ganesh|shivaratri|ram navami|raksha|pongal"
              r"|onam|durga|thaipusam|sankranti"),
    ("Buddhist", r"vesak|buddha|magha puja|asalha"),
    ("Sikh", r"\bguru\b|vaisakhi"),
    ("Christian", r"christmas|easter|good friday|holy|ascension|pentecost|whit monday|epiphany|corpus christi"
                  r"|assumption|all saints|all souls|immaculate|\bsaint\b|carnival|ash wednesday|maundy|palm sunday"
                  r"|trinity|annunciation|nativity"),
]
SYNONYMS = {"Passover": "pesach", "Washington's Birthday": "presidents' day presidents day",
            "Lunar New Year": "chinese new year spring festival", "Diwali": "deepavali divali",
            "Eid al-Fitr": "end of ramadan", "Martin Luther King Jr. Day": "mlk", "Christmas": "xmas",
            "Midsummer Eve": "midsommar", "Vesak": "buddha day"}
"""Other words people search by."""
SAMPLE_YEARS = 16
"""The catalogue lists the names each calendar uses in the last 12 years and the next 3; a name seen only once
(a state funeral, a one-off day off) is left out."""


def _religion(name: str) -> str | None:
    low = name.casefold()
    return next((r for r, pattern in NAME_RELIGION if re.search(pattern, low)), None)


def _entry(key: str, cal: dict[str, Any], category: str, religion: str | None) -> dict[str, Any]:
    name = key.split(":", 1)[1]
    country = cal["code"] if cal["kind"] in ("country", "market") else None
    hay = " ".join(filter(None, [name, SYNONYMS.get(name), cal["name"], country, religion,
                                 RELIGION_WORDS.get(religion or ""), category]))
    return {"key": key, "name": name, "calendar": cal["code"], "country": country, "category": category,
            "religion": religion, "hay": hay.casefold()}


def _calendar_entries(cal: dict[str, Any], years: range) -> list[dict[str, Any]]:
    if cal["kind"] == "religion":
        return [_entry(f"{cal['code']}:{n}", cal, "religious", cal["code"])
                for n in _library_names(cal["code"], years, None)]
    entity = _entity(cal)
    by_cat = {cat: _library_names(cal["code"], years, (cat,)) for cat in entity.supported_categories}
    public = {tuple(ds) for ds in by_cat.get("public", {}).values()}
    out: dict[str, dict[str, Any]] = {}
    for cat in sorted(by_cat, key=lambda c: c != "public"):
        for name, ds in by_cat[cat].items():
            key = f"{cal['code']}:{name}"
            if key in out or SKIP.search(name) or len({d.year for d in ds}) < 2:
                continue
            if cat != "public" and tuple(ds) in public:      # the same days under another name
                continue
            religion = RELIGIOUS.get(cat) or _religion(name)
            out[key] = _entry(key, cal, "religious" if cat in RELIGIOUS else CATEGORY.get(cat, "optional"), religion)
    return list(out.values())


@cache
def catalogue() -> dict[str, dict[str, Any]]:
    """key -> {key, name, calendar, country, category, religion, hay (search words)}; built once per process."""
    this_year = date.today().year
    years = range(this_year - SAMPLE_YEARS + 4, this_year + 4)
    out: dict[str, dict[str, Any]] = {}
    for cal in calendars().values():
        if cal["kind"] != "world":
            out.update((e["key"], e) for e in _calendar_entries(cal, years))
    for key, (category, _rule) in EXTRAS.items():
        code, name = key.split(":", 1)
        if key not in out:
            out[key] = _entry(key, calendars()[code], category, _religion(name))
    return out


def day(key: str, year: int) -> date | None:
    """The holiday's day in one year: the first day of its first run of days that starts in that year (Hanukkah of
    December 2024 runs into January 2025; 2025's Hanukkah starts in December 2025); None when it has none."""
    if key in EXTRAS:
        try:
            return EXTRAS[key][1](year)
        except ValueError:
            return None
    code, name = key.split(":", 1)
    dates = year_names(code, year).get(name, ())
    if not dates:
        return None
    before = set(year_names(code, year - 1).get(name, ())) if dates[0] == date(year, 1, 1) else set()
    every = before | set(dates)
    return next((d for d in dates if d - timedelta(days=1) not in every), None)


def search(text: str, mine: set[str] | frozenset[str] = frozenset()) -> list[dict[str, Any]]:
    """Entries whose name, calendar, country, religion or category hold every word of the text; the best first:
    a whole calendar named, then names that start with the text, then religions and Everywhere, then the calendars
    the operator already has holidays from (mine: "US" puts the United States' Thanksgiving first), then the rest."""
    t = text.casefold().strip()
    words = t.split()
    cals = calendars()
    found = [e for e in catalogue().values() if all(w in e["hay"] for w in words)]

    def rank(e: dict[str, Any]) -> tuple[Any, ...]:
        cal = cals[e["calendar"]]
        whole = t in (cal["name"].casefold(), cal["code"].casefold(), (e["religion"] or "").casefold())
        return (not whole, not e["name"].casefold().startswith(t), KIND_ORDER[cal["kind"]] > 1,
                e["calendar"] not in mine, KIND_ORDER[cal["kind"]], cal["name"],
                e["name"].casefold())
    return sorted(found, key=rank)


def calendar_list() -> list[dict[str, Any]]:
    """Every calendar that offers holidays, with how many: Everywhere, the religions, the countries, the markets."""
    counts: dict[str, int] = {}
    for e in catalogue().values():
        counts[e["calendar"]] = counts.get(e["calendar"], 0) + 1
    cals = [c for c in calendars().values() if counts.get(c["code"])]
    cals.sort(key=lambda c: (KIND_ORDER[c["kind"]], c["name"] if c["kind"] != "religion" else ""))
    return [{"calendar": c["code"], "name": c["name"], "kind": c["kind"], "holidays": counts[c["code"]]} for c in cals]


def entries_of(calendar: str) -> list[dict[str, Any]]:
    return sorted((e for e in catalogue().values() if e["calendar"] == calendar), key=lambda e: e["name"])
