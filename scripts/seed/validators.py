
"""Validation utilities for LumiGrid seed data."""

import re
from collections import Counter
from decimal import Decimal

from lumigrid.models import (
    Device,
    DeviceType,
    EnergySource,
    Installation,
    MarketParticipant,
    Wallet,
    UserRole
)


def validate_regional_data(
    participants: list[MarketParticipant],
    installations: list[Installation],
    devices: list[Device],
    wallets: list[Wallet],
    expected_regions: list[str],
    participants_per_region: int,
) -> None:
    errors = []

    # 1. Participants
    expected_count = len(expected_regions) * participants_per_region

    if len(participants) != expected_count:
        errors.append(f"Expected {expected_count} participants, found {len(participants)}.")

    participant_ids = [p.id for p in participants]

    if None in participant_ids or len(participant_ids) != len(set(participant_ids)):
        errors.append("Missing or duplicate participant IDs.")

    region_counts = Counter(p.region_id for p in participants)

    for region in expected_regions:
        if region_counts[region] != participants_per_region:
            errors.append(
                f"Region {region}: expected {participants_per_region} "
                f"participants, found {region_counts[region]}."
            )

    unexpected_regions = set(region_counts) - set(expected_regions)

    if unexpected_regions:
        errors.append(f"Unexpected regions: {unexpected_regions}.")

    emails = []

    for participant in participants:
        if not participant.name or not participant.name.strip():
            errors.append(f"Participant {participant.id} has no name.")

        email = participant.email

        # Regular expression:
        #   1. [^@\s]+ : at least one char ('@' and ' ' not accepted)
        #   2. '@'
        #   3. [^@\s]+ : at least one char ('@' and ' ' not accepted)
        #   4. '.'
        #   5. [^@\s]+ : at least one char ('@' and ' ' not accepted)

        # Note: '.' is also accepted by [^@\s]+, but 4. ask for a mandatory '.' in the string

        if not email or not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", email):
            errors.append(f"Participant {participant.id} has invalid email.")
        else:
            emails.append(email.casefold())

    if len(emails) != len(set(emails)):
        errors.append("Duplicate participant emails.")

    # 2. Installations
    installations_by_participant = Counter(installation.participant_id for installation in installations)

    for participant in participants:
        count = installations_by_participant[participant.id]

        if count != 1:
            errors.append(
                f"Participant {participant.id}: expected exactly one "
                f"installation, found {count}."
            )

    participant_id_set = set(participant_ids)

    for installation in installations:
        if installation.participant_id not in participant_id_set:
            errors.append(
                f"Installation {installation.id} references an unknown participant."
            )

        if not installation.name or not installation.name.strip():
            errors.append(f"Installation {installation.id} has no name.")

    installation_ids = [i.id for i in installations]

    if None in installation_ids or len(installation_ids) != len(set(installation_ids)):
        errors.append("Missing or duplicate installation IDs.")

    # 3. Devices
    devices_by_installation = {}

    for device in devices:
        devices_by_installation.setdefault(
            device.installation_id, []
        ).append(device)

    device_ids = [d.id for d in devices]

    if None in device_ids or len(device_ids) != len(set(device_ids)):
        errors.append("Missing or duplicate device IDs.")

    installation_id_set = set(installation_ids)
    serial_numbers = []

    for device in devices:
        if device.installation_id not in installation_id_set:
            errors.append(
                f"Device {device.id} references an unknown installation."
            )

        if not device.name or not device.name.strip():
            errors.append(f"Device {device.id} has no name.")

        if not device.serial_number:
            errors.append(f"Device {device.id} has no serial number.")
        else:
            serial_numbers.append(device.serial_number.casefold())

        if device.device_type not in list(DeviceType):
            errors.append(f"Device {device.id} has an invalid device type.")
            continue

        for field in ("production_max_kw", "capacity_max_kwh", "selling_price_eur_kwh"):
            value = getattr(device, field)

            if value is not None and value < 0:
                errors.append(f"Device {device.id} has negative {field}.")

        # METER validation rules
        if device.device_type == DeviceType.METER:
            if device.energy_source is not None:
                errors.append("Meter cannot have an energy source.")

            if any(getattr(device, field) is not None for field in ("production_max_kw", "capacity_max_kwh", "selling_price_eur_kwh")):
                errors.append(f"Meter {device.id} has incompatible fields.")

        # GENERATOR validation rules
        elif device.device_type == DeviceType.GENERATOR:
            if device.energy_source not in list(EnergySource):
                errors.append(f"Generator {device.id} has invalid energy source.")

            if (device.production_max_kw is None or device.production_max_kw <= 0):
                errors.append(f"Generator {device.id} has invalid production capacity.")

            if device.capacity_max_kwh is not None:
                errors.append(f"Generator {device.id} cannot have battery capacity.")

            if (device.selling_price_eur_kwh is None or device.selling_price_eur_kwh <= 0):
                errors.append(f"Generator {device.id} has invalid selling price.")

        # BATTERY validation rules
        elif device.device_type == DeviceType.BATTERY:
            if device.energy_source is not None:
                errors.append(f"Battery {device.id} cannot have an energy source.")

            if (device.capacity_max_kwh is None or device.capacity_max_kwh <= 0):
                errors.append(f"Battery {device.id} has invalid capacity.")

            if device.production_max_kw is not None:
                errors.append(f"Battery {device.id} cannot have production capacity.")

            if device.selling_price_eur_kwh is not None:
                errors.append(f"Battery {device.id} cannot have a selling price.")


    if len(serial_numbers) != len(set(serial_numbers)):
        errors.append("Duplicate device serial numbers.")

    # 4. Installation-device consistency
    for installation in installations:
        installation_devices = devices_by_installation.get(installation.id, [])
        meters = [d for d in installation_devices if d.device_type == DeviceType.METER]

        if len(meters) != 1:
            errors.append(
                f"Installation {installation.id}: expected exactly one meter, "
                f"found {len(meters)}."
            )

        total_capacity = sum(
            (
                d.capacity_max_kwh
                for d in installation_devices
                if d.device_type == DeviceType.BATTERY
                and d.capacity_max_kwh is not None
            ), Decimal("0"),
        )

        total_production = sum(
            (
                d.production_max_kw
                for d in installation_devices
                if d.device_type == DeviceType.GENERATOR
                and d.production_max_kw is not None
            ), Decimal("0"),
        )

        expected_capacity = total_capacity if total_capacity > 0 else None
        expected_production = total_production if total_production > 0 else None

        if installation.capacity_max_kwh != expected_capacity:
            errors.append(f"Installation {installation.id}: inconsistent battery capacity.")

        if installation.production_max_kw != expected_production:
            errors.append(f"Installation {installation.id}: inconsistent production capacity.")

        for field in ("capacity_max_kwh", "production_max_kw"):
            value = getattr(installation, field)

            if value is not None and value < 0:
                errors.append(f"Installation {installation.id} has negative {field}.")

    # 5. Wallets
    wallet_participant_ids = [w.participant_id for w in wallets]

    if len(wallet_participant_ids) != len(set(wallet_participant_ids)):
        errors.append("Multiple wallets found for the same participant.")

    if set(wallet_participant_ids) != participant_id_set:
        errors.append("Wallets do not match market participants.")

    for wallet in wallets:
        for field in ("balance_eur", "sold_net_eur", "paid_net_eur"):
            value = getattr(wallet, field)

            if value is None:
                errors.append(f"Wallet {wallet.participant_id} has missing {field}.")

            elif value < 0:
                errors.append(f"Wallet {wallet.participant_id} has negative {field}.")

    if errors:
        raise ValueError("Regional seed validation failed:\n- " + "\n- ".join(errors))




def validate_global_data(
    participants,
    users,
    administrators,
    actions,
    logs,
) -> None:
    """Validate Global users, administrators, action definitions and audit logs."""

    def require(condition: bool, message: str) -> None:
        if not condition:
            raise ValueError(f"Global validation failed: {message}")

    participant_by_id = {participant.id: participant for participant in participants}
    user_by_id = {user.id: user for user in users}
    administrator_by_id = {
        administrator.id: administrator
        for administrator in administrators
    }
    action_by_id = {action.id: action for action in actions}

    # Identity uniqueness.
    require(
        len(user_by_id) == len(users),
        "Duplicate Global user IDs.",
    )
    require(
        len({user.email.lower() for user in users}) == len(users),
        "Duplicate Global user emails.",
    )
    require(
        len(administrator_by_id) == len(administrators),
        "Duplicate administrator IDs.",
    )
    require(
        len(action_by_id) == len(actions),
        "Duplicate administrator action IDs.",
    )

    # Every Regional participant must have exactly one matching Global account.
    participant_users = [
        user for user in users
        if user.role == UserRole.MARKET_PARTICIPANT
    ]

    require(
        len(participant_users) == len(participants),
        "Global Market Participant count does not match Regional.",
    )

    for participant_id, participant in participant_by_id.items():
        user = user_by_id.get(participant_id)

        require(
            user is not None,
            f"Missing Global account for Regional participant {participant_id}.",
        )
        require(
            user.role == UserRole.MARKET_PARTICIPANT,
            f"Incorrect role for participant {participant_id}.",
        )
        require(
            user.legal_full_name == participant.name,
            f"Name mismatch for participant {participant_id}.",
        )
        require(
            user.email.lower() == participant.email.lower(),
            f"Email mismatch for participant {participant_id}.",
        )

        participant_region = (
            participant.region_id.value
            if hasattr(participant.region_id, "value")
            else str(participant.region_id)
        )

        require(
            user.region_id == participant_region,
            f"Region mismatch for participant {participant_id}.",
        )
        require(
            bool(user.password_hash),
            f"Missing password hash for participant {participant_id}.",
        )

    # Administrator accounts and privilege records must match.
    admin_users = [
        user for user in users
        if user.role == UserRole.ADMINISTRATOR
    ]

    require(
        len(admin_users) == len(administrators),
        "Administrator account count does not match administrator records.",
    )

    for administrator in administrators:
        user = user_by_id.get(administrator.id)

        require(
            user is not None,
            f"Missing Global user for administrator {administrator.id}.",
        )
        require(
            user.role == UserRole.ADMINISTRATOR,
            f"Incorrect role for administrator {administrator.id}.",
        )
        require(
            bool(user.password_hash),
            f"Missing password hash for administrator {administrator.id}.",
        )
        require(
            1 <= administrator.admin_level <= 5,
            f"Invalid admin level for {administrator.id}.",
        )

    for user in admin_users:
        require(
            user.id in administrator_by_id,
            f"Administrator user {user.id} has no Administrator record.",
        )

    # Action definitions.
    require(
        len(actions) == 6,
        f"Expected 6 administrator actions, found {len(actions)}.",
    )

    action_names = [action.action for action in actions]
    require(
        len(set(action_names)) == len(action_names),
        "Duplicate administrator action names.",
    )

    for action in actions:
        require(
            bool(action.action),
            "Administrator action has an empty name.",
        )
        require(
            1 <= action.minimum_required_level <= 5,
            f"Invalid minimum level for action {action.action}.",
        )

    # Audit log references and composite primary key uniqueness.
    log_keys = set()

    for log in logs:
        require(
            log.admin_id in administrator_by_id,
            f"Audit log references unknown administrator {log.admin_id}.",
        )
        require(
            log.action_id in action_by_id,
            f"Audit log references unknown action {log.action_id}.",
        )
        require(
            log.ts is not None,
            "Audit log has no timestamp.",
        )

        key = (log.admin_id, log.action_id, log.ts)
        require(
            key not in log_keys,
            f"Duplicate audit log primary key: {key}.",
        )
        log_keys.add(key)

        if log.target_user_id is not None:
            require(
                log.target_user_id in user_by_id,
                f"Audit log references unknown target user {log.target_user_id}.",
            )

    require(
        len(logs) >= 1,
        "No initial audit logs were generated.",
    )




def validate_readings_data(
    readings,
    devices,
    interval_minutes: int,
    expected_readings_per_device: int,
) -> None:
    """Validate generated time-series readings."""

    from collections import Counter
    from decimal import Decimal

    errors = []

    device_by_id = {device.id: device for device in devices}
    reading_counts = Counter()
    primary_keys = set()

    for reading in readings:
        device = device_by_id.get(reading.device_id)

        if device is None:
            errors.append(
                f"Reading references unknown device {reading.device_id}."
            )
            continue

        if not device.active:
            errors.append(
                f"Reading references inactive device {reading.device_id}."
            )

        key = (reading.device_id, reading.interval_start)

        if key in primary_keys:
            errors.append(f"Duplicate reading primary key: {key}.")

        primary_keys.add(key)
        reading_counts[reading.device_id] += 1

        if reading.interval_start.tzinfo is None:
            errors.append("Reading interval_start must be timezone-aware.")

        if reading.received_at is None:
            errors.append("Reading has no received_at timestamp.")

        for field in (
            "produced_kwh",
            "consumed_kwh",
            "discharged_kwh",
        ):
            value = getattr(reading, field)

            if value is None or value < Decimal("0"):
                errors.append(
                    f"Reading has invalid {field}."
                )

        stored = reading.stored_energy_kwh

        if stored is not None and stored < Decimal("0"):
            errors.append("Reading has negative stored energy.")

        if device.device_type == DeviceType.METER:
            if reading.discharged_kwh != Decimal("0.0000"):
                errors.append("Meter cannot discharge energy.")

            if stored is not None:
                errors.append("Meter cannot have stored energy.")

        elif device.device_type == DeviceType.GENERATOR:
            if reading.consumed_kwh != Decimal("0.0000"):
                errors.append("Generator cannot consume energy.")

            if reading.discharged_kwh != Decimal("0.0000"):
                errors.append("Generator cannot discharge energy.")

            if stored is not None:
                errors.append("Generator cannot have stored energy.")

            maximum = (
                Decimal(str(device.production_max_kw))
                * Decimal(interval_minutes)
                / Decimal("60")
            )

            if reading.produced_kwh > maximum:
                errors.append(
                    f"Generator {device.id} exceeds maximum production."
                )

        elif device.device_type == DeviceType.BATTERY:
            if reading.produced_kwh != Decimal("0.0000"):
                errors.append("Battery cannot produce energy.")

            if stored is None:
                errors.append("Battery reading has no stored energy.")

            elif stored > Decimal(str(device.capacity_max_kwh)):
                errors.append(
                    f"Battery {device.id} exceeds maximum capacity."
                )

    for device in devices:
        count = reading_counts[device.id]

        if device.active and count != expected_readings_per_device:
            errors.append(
                f"Device {device.id}: expected "
                f"{expected_readings_per_device} readings, found {count}."
            )

        if not device.active and count:
            errors.append(
                f"Inactive device {device.id} has readings."
            )

    if errors:
        raise ValueError(
            "Readings validation failed:\n- " + "\n- ".join(errors)
        )
