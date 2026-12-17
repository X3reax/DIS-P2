"""Smooth, deterministic, STATELESS reading profiles.

Shared by the Readings seeder (history) and the live meter simulator so both
produce the same continuous curves. Every value is a pure function of
(seed, device id, interval start): no RNG state, no dependence on how many
intervals were generated before, hence history and live data join seamlessly
and any interval can be regenerated on its own.

Shape:  daily profile (deterministic)  x  slowly varying noise (smooth).
Noise is "value noise": hashed random values at knots (e.g. every 2 h),
smoothly interpolated, so neighbouring 15-minute intervals differ only a little.
"""

import hashlib
import math
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from zoneinfo import ZoneInfo

HELSINKI_TIME_ZONE = ZoneInfo("Europe/Helsinki")
BATTERY_EFFICIENCY = 0.95
DEFAULT_GENERATOR_KW = 5.0
DEFAULT_BATTERY_KWH = 10.0


def _unit(key: str) -> float:
    """Stable pseudo-random float in [0, 1) derived from a string."""
    digest = hashlib.blake2b(key.encode("utf-8"), digest_size=8).digest()
    return int.from_bytes(digest, "big") / 2**64


def _smooth_noise(key: str, minutes: int, knot_minutes: int) -> float:
    """Smooth noise in [-1, 1]; changes slowly on a ~knot_minutes time scale."""
    k, rem = divmod(minutes, knot_minutes)
    frac = rem / knot_minutes
    ease = frac * frac * (3 - 2 * frac)
    a, b = _unit(f"{key}:{k}"), _unit(f"{key}:{k + 1}")
    return (a + (b - a) * ease) * 2 - 1


def _utc(ts: datetime) -> datetime:
    return ts.replace(tzinfo=timezone.utc) if ts.tzinfo is None else ts.astimezone(timezone.utc)


def _minutes(ts: datetime) -> int:
    return int(_utc(ts).timestamp() // 60)


def local_hour(ts: datetime) -> float:
    local_time = _utc(ts).astimezone(HELSINKI_TIME_ZONE)
    return local_time.hour + local_time.minute / 60


def _bump(hour: float, centre: float, width: float) -> float:
    d = abs(hour - centre)
    d = min(d, 24 - d)
    return math.exp(-(d * d) / (2 * width * width))


def _q(value: float) -> Decimal:
    return Decimal(f"{max(value, 0.0):.4f}")


def _name(value) -> str:
    return value.value if hasattr(value, "value") else str(value)


def _meter(prefix: str, ts: datetime, hours: float) -> dict:
    h = local_hour(ts)
    household = 0.7 + 0.8 * _unit(f"{prefix}:size")  # 0.7 .. 1.5
    kw = household * (
        0.35 + 0.55 * _bump(h, 7.5, 1.3) + 1.00 * _bump(h, 19.0, 2.5) + 0.15 * _bump(h, 13.0, 3.0)
    )
    kw *= 1 + 0.12 * _smooth_noise(f"{prefix}:load", _minutes(ts), 45)
    return {
        "produced_kwh": _q(0),
        "consumed_kwh": _q(kw * hours),
        "discharged_kwh": _q(0),
        "stored_energy_kwh": None,
    }


def _generator(prefix: str, ts: datetime, hours: float, source: str, max_kw: float) -> dict:
    max_energy = max_kw * hours
    m = _minutes(ts)
    h = local_hour(ts)

    if source == "SOLAR_PANEL":
        envelope = math.sin(math.pi * (h - 6) / 14) if 6 <= h <= 20 else 0.0
        cloud = min(1.0, max(0.3, 0.7 + 0.3 * _smooth_noise(f"{prefix}:cloud", m, 120)))
        factor = max(0.0, envelope) * cloud
    elif source == "WIND_TURBINE":
        factor = 0.45 + 0.30 * _smooth_noise(f"{prefix}:wind", m, 180)
    elif source == "HYDRO_DAM":
        factor = 0.60 + 0.05 * _smooth_noise(f"{prefix}:flow", m, 240)
    elif source == "NUCLEAR_PLANT":
        factor = 0.90 + 0.02 * _smooth_noise(f"{prefix}:core", m, 360)
    else:
        factor = 0.40 + 0.15 * _smooth_noise(f"{prefix}:other", m, 120)

    return {
        "produced_kwh": _q(min(max_energy, max_energy * factor)),
        "consumed_kwh": _q(0),
        "discharged_kwh": _q(0),
        "stored_energy_kwh": None,
    }


def _battery_fraction(prefix: str, ts: datetime) -> float:
    """State of charge (0..1): fills during the day, drains in the evening/night."""
    amplitude = 0.25 + 0.08 * _smooth_noise(f"{prefix}:amp", _minutes(ts), 1440)
    phase = (_unit(f"{prefix}:phase") - 0.5) * 0.5
    return 0.5 + amplitude * math.sin(2 * math.pi * (local_hour(ts) - 9) / 24 + phase)


def _battery(prefix: str, ts: datetime, interval_minutes: int, capacity: float) -> dict:
    before = capacity * _battery_fraction(prefix, ts)
    after = capacity * _battery_fraction(prefix, ts + timedelta(minutes=interval_minutes))
    delta = after - before  # change of stored energy over the interval

    consumed = delta / BATTERY_EFFICIENCY if delta > 0 else 0.0  # charging
    discharged = -delta * BATTERY_EFFICIENCY if delta < 0 else 0.0  # discharging
    return {
        "produced_kwh": _q(0),
        "consumed_kwh": _q(consumed),
        "discharged_kwh": _q(discharged),
        "stored_energy_kwh": _q(min(max(after, 0.0), capacity)),
    }


def device_reading(
    device_type,
    device_id,
    interval_start: datetime,
    *,
    seed: int = 0,
    interval_minutes: int = 15,
    energy_source=None,
    production_max_kw=None,
    capacity_max_kwh=None,
) -> dict:
    """Reading values (Decimal, 4 dp) for one device and one interval."""
    kind = _name(device_type)
    prefix = f"lumigrid-readings:{seed}:{device_id}"
    hours = interval_minutes / 60

    if kind == "METER":
        return _meter(prefix, interval_start, hours)

    if kind == "GENERATOR":
        max_kw = float(production_max_kw) if production_max_kw else DEFAULT_GENERATOR_KW
        source = _name(energy_source) if energy_source is not None else "OTHER"
        return _generator(prefix, interval_start, hours, source, max_kw)

    if kind == "BATTERY":
        capacity = float(capacity_max_kwh) if capacity_max_kwh else DEFAULT_BATTERY_KWH
        return _battery(prefix, interval_start, interval_minutes, capacity)

    raise ValueError(f"Unsupported device type: {device_type}")
