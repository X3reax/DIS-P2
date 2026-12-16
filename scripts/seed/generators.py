
"""Data generators for LumiGrid seed scripts."""

from decimal import Decimal
from random import Random
import unicodedata


# https://nimipalvelu.dvv.fi/en/most-popular-forenames
FIRST_NAMES = [
    # Male names
    "Juhani", "Johannes", "Olavi", "Antero", "Tapani", "Kalevi", "Tapio", "Mikael", "Matti", "Ilmari",
    "Pekka", "Heikki", "Matias", "Sakari", "Antti", "Veikko", "Petteri", "Erkki", "Eino", "Lauri",

    # Female names
    "Maria", "Helena", "Johanna", "Anneli", "Kaarina", "Anna", "Marjatta", "Sofia", "Liisa", "Annikki",
    "Hannele", "Emilia", "Elina", "Kristiina", "Aino", "Tuulikki", "Kyllikki", "Susanna", "Inkeri", "Maarit"
]

# https://nimipalvelu.dvv.fi/en/most-common-surnames
LAST_NAMES = [
    "Korhonen", "Virtanen", "Mäkinen", "Nieminen", "Mäkelä", "Laine", "Hämäläinen", "Heikkinen", "Koskinen", "Järvinen",
    "Lehtonen", "Lehtinen", "Saarinen", "Niemi", "Salminen", "Heinonen", "Heikkilä", "Kinnunen", "Salonen", "Salo",
    "Turunen", "Laitinen", "Karjalainen", "Rantanen", "Tuominen", "Mattila", "Jokinen", "Savolainen", "Ojala", "Ahonen"
]

ENERGY_SOURCES = ["SOLAR_PANEL", "WIND_TURBINE"]
ENERGY_SOURCE_WEIGHTS_BY_REGION = {
    "SOUTH_WEST_FINLAND": (70, 30),
    "SOUTH_EAST_FINLAND": (70, 30),
    "NORTH_FINLAND": (30, 70),
}

RESOURCE_TYPES = ["GENERATOR", "BATTERY"]


def random_item(rng: Random, items: list):
    return rng.choice(items)


def specific_name(pos: int) -> str:
    return f"{FIRST_NAMES[pos]} {LAST_NAMES[pos]}"


def random_name(rng: Random) -> str:
    return f"{random_item(rng, FIRST_NAMES)} {random_item(rng, LAST_NAMES)}"


def admin_email(number: int = 0) -> str:
    suffix = str(number) if number > 0 else ""

    return f"admin{suffix}@lumigrid.fi"


def sanitize_email(email: str) -> str:
    replacements = {
        "ä": "a",
        "ö": "o",
        "å": "a",
    }

    email = email.strip().lower()

    for char, replacement in replacements.items():
        email = email.replace(char, replacement)

    return email


def random_email(name: str, number: int = 0) -> str:
    first, last = name.lower().split(" ", 1)
    suffix = str(number) if number > 0 else ""

    return sanitize_email(f"{first}.{last}{suffix}@lumigrid.fi")


def random_decimal(rng: Random, minimum: float, maximum: float, places: int = 2) -> Decimal:
    value = rng.uniform(minimum, maximum)
    return Decimal(str(round(value, places)))


def random_integer(rng: Random, minimum: int, maximum: int) -> int:
    if minimum > maximum:
        raise ValueError("Minimum cannot be greater than maximum.")

    return rng.randint(minimum, maximum)


def random_energy_source(rng: Random, region_id: str) -> str:
    return rng.choices(
        ENERGY_SOURCES,
        weights=ENERGY_SOURCE_WEIGHTS_BY_REGION[region_id],
        k=1,
    )[0]


def random_resource_type(rng: Random) -> str:
    return random_item(rng, RESOURCE_TYPES)
