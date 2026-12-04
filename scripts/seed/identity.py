"""Region-independent identity for seeded entities.

Rule: every identity attribute (UUIDs, serial numbers, name, e-mail, device
mix) is a pure function of (config seed, global participant number N).
The region is only an *attribute* assigned afterwards by ``assign_region``.

Consequences:
  * Seeding one region at a time (multi-region) or all regions into one DB
    (single-region compose) produces identical rows for the same participant.
  * IDs/e-mails never collide across regional databases.
  * Renaming, reordering or adding regions never changes an existing ID,
    serial or e-mail (append new regions at the end of the config list).
"""

from dataclasses import dataclass
from random import Random
import uuid

from scripts.seed.common import make_id
from scripts.seed.generators import (
    FIRST_NAMES,
    LAST_NAMES,
    random_email,
    random_name,
)

DEVICE_SLOTS_PER_INSTALLATION = 100  # slot 0 = meter, 1..99 = resources


@dataclass(frozen=True)
class Person:
    number: int  # global, 1-based, region independent
    region: str
    name: str
    email: str

    @property
    def id(self) -> uuid.UUID:
        return participant_id(self.number)


def participant_id(number: int) -> uuid.UUID:
    return make_id("USER", number)


def installation_id(number: int) -> uuid.UUID:
    """One installation per participant, so it shares the participant number."""
    return make_id("INSTALLATION", number)


def device_id(number: int, slot: int) -> uuid.UUID:
    if not 0 <= slot < DEVICE_SLOTS_PER_INSTALLATION:
        raise ValueError(f"Device slot out of range: {slot}")
    return make_id("DEVICE", number * DEVICE_SLOTS_PER_INSTALLATION + slot)


def device_serial(number: int, slot: int) -> str:
    return f"LG-P{number:06d}-D{slot:02d}"


def participant_rng(seed: int, number: int) -> Random:
    """Independent RNG per participant, so results do not depend on order."""
    return Random(f"lumigrid-participant:{seed}:{number}")


def assign_region(number: int, regions: list[str], per_region: int) -> str:
    """The ONLY place where region and participant number are related.

    Default: consecutive blocks of ``per_region`` participants in the order of
    the configured region list. Append new regions at the end to keep every
    existing participant where it is.
    """
    block = (number - 1) // per_region
    if block >= len(regions):
        raise ValueError(f"Participant {number} exceeds the configured regions.")
    return regions[block]


def build_population(config: dict, seed: int) -> list[Person]:
    """Generate the FULL population deterministically (all regions).

    Callers filter by region afterwards. Generating everyone is required so
    that e-mail de-duplication (an occurrence counter in global order) gives
    the same result no matter which region is being seeded.
    """
    regions = config.get("all_regions") or config["regions"]
    per_region = config["participants_per_region"]
    demo_names: dict[str, str] = config.get("demo_names", {})

    people: list[Person] = []

    # Demo accounts own their plain e-mail: random participants that happen to
    # draw the same name get a numeric suffix, never the demo user.
    demo_emails = {random_email(name, 0) for name in demo_names.values()}
    seen: dict[str, int] = {email: 1 for email in demo_emails}

    for number in range(1, len(regions) * per_region + 1):
        region = assign_region(number, regions, per_region)
        first_of_block = (number - 1) % per_region == 0

        if first_of_block and region in demo_names:
            name = demo_names[region]
            email = random_email(name, 0)
        else:
            name = random_name(participant_rng(seed, number))
            base = random_email(name, 0)
            occurrence = seen.get(base, 0)
            seen[base] = occurrence + 1
            email = base if occurrence == 0 else random_email(name, occurrence)

        people.append(Person(number, region, name, email))

    return people
