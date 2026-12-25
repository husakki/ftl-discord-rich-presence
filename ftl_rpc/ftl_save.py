"""Binary parser for FTL: Faster Than Light ``continue.sav`` files.

Supports format 11 (FTL 1.6.x) as well as legacy formats 7, 8, 9 (FTL 1.5.x)
and format 2 (FTL 1.03.3). Uses only Python 3 standard library.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
import struct

from .sector_tree import fallback_sector_name, resolve_sector_name
from .ships import get_ship_layout, resolve_ship

_SUPPORTED_FORMATS = frozenset({2, 7, 8, 9, 11})
_AE_FORMATS = frozenset({7, 8, 9, 11})
_MASTERY_FORMATS = frozenset({8, 9, 11})

_DIFFICULTY_MAP: dict[int, str] = {
    0: "Easy",
    1: "Normal",
    2: "Hard",
}

_MAX_STRING_LEN = 1_000_000
_MAX_LIST_COUNT = 100_000


@dataclass(frozen=True)
class FtlRunState:
    ship_blueprint_id: str
    ship_class: str          # e.g. "Kestrel Cruiser"
    ship_type: str           # "A", "B", "C"
    ship_name: str           # e.g. "The Kestrel"
    sector_number: int       # 1..8
    sector_name: str         # e.g. "Civilian Sector", "Engi Controlled Sector", "The Last Stand"
    difficulty: str          # "Easy", "Normal", "Hard"
    dlc_enabled: bool
    beacons_explored: int
    ships_defeated: int
    sector_tree_seed: int
    is_hidden_sector: bool


class _ParseError(ValueError):
    """Internal binary misalignment / truncation error during save parsing."""


class _BinaryReader:
    """Sequential little-endian reader for FTL binary save streams."""

    __slots__ = ("_buf", "_len", "_pos", "_encoding")

    def __init__(self, data: bytes, encoding: str = "utf-8") -> None:
        self._buf = data
        self._len = len(data)
        self._pos = 0
        self._encoding = encoding

    def set_encoding(self, encoding: str) -> None:
        self._encoding = encoding

    def read_int(self) -> int:
        end = self._pos + 4
        if end > self._len:
            raise _ParseError(f"Unexpected EOF reading int32 at offset {self._pos}")
        val = struct.unpack_from("<i", self._buf, self._pos)[0]
        self._pos = end
        return val

    def read_bool(self) -> bool:
        return self.read_int() != 0

    def read_count(self, label: str = "count") -> int:
        count = self.read_int()
        if count < 0 or count > _MAX_LIST_COUNT:
            raise _ParseError(f"Invalid {label} ({count}) at offset {self._pos - 4}")
        return count

    def read_string(self) -> str:
        length = self.read_int()
        if length < 0 or length > _MAX_STRING_LEN:
            raise _ParseError(f"Invalid string length ({length}) at offset {self._pos - 4}")
        end = self._pos + length
        if end > self._len:
            raise _ParseError(f"Unexpected EOF reading string of length {length} at offset {self._pos}")
        raw = self._buf[self._pos : end]
        self._pos = end
        return raw.decode(self._encoding, errors="replace")

    def skip_ints(self, count: int) -> None:
        if count < 0:
            raise _ParseError(f"Negative skip_ints ({count})")
        end = self._pos + (count * 4)
        if end > self._len:
            raise _ParseError(f"Unexpected EOF skipping {count} ints at offset {self._pos}")
        self._pos = end


def _skip_crew_member(reader: _BinaryReader, file_format: int) -> None:
    reader.read_string()  # name
    race = reader.read_string()

    # enemyBoardingDrone, health, spriteX, spriteY, roomId, roomSquare, playerControlled
    reader.skip_ints(7)

    if file_format in _AE_FORMATS:
        reader.skip_ints(2)  # cloneReady, deathOrder
        tint_count = reader.read_count("spriteTintCount")
        reader.skip_ints(tint_count)
        reader.skip_ints(3)  # mindControlled, savedRoomSquare, savedRoomId

    # 6 skills + male + 5 lifetime stats (repairs, kills, evasions, jumps, masteries)
    reader.skip_ints(12)

    if file_format in _AE_FORMATS:
        # stunTicks, healthBoost, clonebayPriority, damageBoost, unknownLambda, universalDeathCount
        reader.skip_ints(6)

        if file_format in _MASTERY_FORMATS:
            reader.skip_ints(12)  # 6 skills * 2 mastery booleans

        reader.skip_ints(1)  # unknownNu
        reader.skip_ints(7)  # teleportAnim (AnimState: 2 bools + 5 ints)
        reader.skip_ints(1)  # unknownPhi

        if race == "crystal":
            reader.skip_ints(3)  # lockdownRechargeTicks, lockdownRechargeTicksGoal, unknownOmega


def _skip_player_ship(
    reader: _BinaryReader,
    file_format: int,
    fallback_blueprint_id: str,
) -> None:
    ship_blueprint_id = reader.read_string()
    reader.read_string()  # shipName
    reader.read_string()  # shipGfxBaseName

    layout = get_ship_layout(ship_blueprint_id) or get_ship_layout(fallback_blueprint_id)
    if layout is None:
        raise _ParseError(f"Unknown ship layout for blueprint {ship_blueprint_id!r}")
    room_squares, door_count = layout

    starting_crew_count = reader.read_count("startingCrewCount")
    for _ in range(starting_crew_count):
        reader.read_string()  # race
        reader.read_string()  # name

    if file_format in _AE_FORMATS:
        reader.skip_ints(4)  # hostile, jumpChargeTicks, jumping, jumpAnimTicks

    reader.skip_ints(5)  # hull, fuel, droneParts, missiles, scrap

    crew_count = reader.read_count("crewCount")
    for _ in range(crew_count):
        _skip_crew_member(reader, file_format)

    reader.read_int()  # reservePowerCapacity

    # SystemType order:
    # 0:SHIELDS, 1:ENGINES, 2:OXYGEN, 3:WEAPONS, 4:DRONE_CTRL, 5:MEDBAY,
    # 6:PILOT, 7:SENSORS, 8:DOORS, 9:TELEPORTER, 10:CLOAKING, 11:ARTILLERY,
    # (AE) 12:BATTERY, 13:CLONEBAY, 14:MIND, 15:HACKING
    system_count = 16 if file_format in _AE_FORMATS else 12
    system_capacities: list[int] = []
    for _ in range(system_count):
        capacity = reader.read_int()
        if capacity < 0 or capacity > 32:
            raise _ParseError(f"Invalid system capacity ({capacity})")
        system_capacities.append(capacity)
        if capacity > 0:
            reader.skip_ints(6)  # power..damageProgress
            if file_format in _AE_FORMATS:
                reader.skip_ints(6)  # batteryPower..temporaryCapacityDivisor

    if file_format in _AE_FORMATS:
        if system_capacities[13] > 0:  # CLONEBAY
            reader.skip_ints(3)
        if system_capacities[12] > 0:  # BATTERY
            reader.skip_ints(3)
        # ShieldsInfo is always written, even when ship has no shields system.
        reader.skip_ints(12)
        if system_capacities[10] > 0:  # CLOAKING
            reader.skip_ints(4)

    for num_squares in room_squares:
        oxygen = reader.read_int()
        if oxygen < 0 or oxygen > 100:
            raise _ParseError(f"Invalid room oxygen ({oxygen})")
        reader.skip_ints(num_squares * 3)  # fireHealth, ignitionProgress, extinguishmentProgress
        if file_format in _AE_FORMATS:
            reader.read_int()  # stationSquare
            station_dir = reader.read_int()
            if station_dir < 0 or station_dir > 4:
                raise _ParseError(f"Invalid room stationDirection ({station_dir})")

    breach_count = reader.read_count("breachCount")
    reader.skip_ints(breach_count * 3)  # x, y, health

    door_ints = 7 if file_format in _AE_FORMATS else 2
    reader.skip_ints(door_count * door_ints)

    if file_format in _AE_FORMATS:
        reader.read_int()  # cloakAnimTicks

    if file_format in _MASTERY_FORMATS:
        crystal_count = reader.read_count("lockdownCrystalCount")
        reader.skip_ints(crystal_count * 12)

    weapon_count = reader.read_count("weaponCount")
    for _ in range(weapon_count):
        reader.read_string()  # weaponId
        reader.read_bool()  # armed
        if file_format == 2:
            reader.read_int()  # cooldownTicks

    drone_count = reader.read_count("droneCount")
    for _ in range(drone_count):
        reader.read_string()  # droneId
        reader.skip_ints(7)  # armed, playerControlled, bodyX, bodyY, bodyRoomId, bodyRoomSquare, health

    augment_count = reader.read_count("augmentCount")
    for _ in range(augment_count):
        reader.read_string()


def parse_continue_sav_bytes(data: bytes) -> FtlRunState:
    """Parse raw bytes of an FTL ``continue.sav`` file into an :class:`FtlRunState`.

    Raises:
        ValueError: If the file header itself is truncated, corrupt, or unsupported.
    """
    reader = _BinaryReader(data)

    file_format = reader.read_int()
    if file_format not in _SUPPORTED_FORMATS:
        raise ValueError(f"Unsupported FTL save format: {file_format}")

    # FTL 1.6.1+ (format 11) switched string encoding to UTF-8; earlier versions used Windows-1252.
    reader.set_encoding("utf-8" if file_format >= 11 else "cp1252")

    random_native = reader.read_bool() if file_format == 11 else True
    dlc_enabled = reader.read_bool() if file_format in _AE_FORMATS else False

    diff_flag = reader.read_int()
    difficulty = _DIFFICULTY_MAP.get(diff_flag)
    if difficulty is None or (diff_flag == 2 and file_format not in _AE_FORMATS):
        raise ValueError(f"Unsupported difficulty flag: {diff_flag}")

    ships_defeated = reader.read_int()
    beacons_explored = reader.read_int()
    _scrap_collected = reader.read_int()
    _crew_hired = reader.read_int()

    player_ship_name = reader.read_string()
    player_ship_blueprint_id = reader.read_string()
    one_based_sector_number = reader.read_int()
    _unknown_beta = reader.read_int()

    ship_class, ship_type, resolved_ship_name = resolve_ship(
        player_ship_blueprint_id, player_ship_name
    )

    # Attempt full body parse to reach sectorTreeSeed, sectorVisitation,
    # sectorNumber (0-based), and sectorIsHiddenCrystalWorlds.
    # If modded fields or unknown layouts cause misalignment, fall back cleanly to header.
    try:
        state_var_count = reader.read_count("stateVarCount")
        for _ in range(state_var_count):
            reader.read_string()
            reader.read_int()

        _skip_player_ship(reader, file_format, player_ship_blueprint_id)

        cargo_count = reader.read_count("cargoCount")
        for _ in range(cargo_count):
            reader.read_string()

        sector_tree_seed = reader.read_int()
        _sector_layout_seed = reader.read_int()
        _rebel_fleet_offset = reader.read_int()
        _rebel_fleet_fudge = reader.read_int()
        _rebel_pursuit_mod = reader.read_int()

        if file_format in _AE_FORMATS:
            reader.read_int()     # currentBeaconId
            reader.read_bool()    # waiting
            reader.read_int()     # waitEventSeed
            reader.read_string()  # unknownEpsilon
            reader.skip_ints(6)   # sectorHazardsVisible..rebelFlagshipBaseTurns
        else:
            reader.skip_ints(4)   # sectorHazardsVisible..rebelFlagshipMoving

        visitation_count = reader.read_count("sectorVisitationCount")
        sector_visitation = [reader.read_bool() for _ in range(visitation_count)]

        sector_number_zero = reader.read_int()
        if not (0 <= sector_number_zero <= 7):
            raise _ParseError(f"Out-of-range 0-based sectorNumber ({sector_number_zero})")

        is_hidden_sector = reader.read_bool()

        sector_name = resolve_sector_name(
            sector_tree_seed=sector_tree_seed,
            sector_visitation=sector_visitation,
            sector_number=sector_number_zero,
            dlc_enabled=dlc_enabled,
            random_native=random_native,
            is_hidden_crystal_worlds=is_hidden_sector,
        )

        return FtlRunState(
            ship_blueprint_id=player_ship_blueprint_id,
            ship_class=ship_class,
            ship_type=ship_type,
            ship_name=resolved_ship_name,
            sector_number=sector_number_zero + 1,
            sector_name=sector_name,
            difficulty=difficulty,
            dlc_enabled=dlc_enabled,
            beacons_explored=beacons_explored,
            ships_defeated=ships_defeated,
            sector_tree_seed=sector_tree_seed,
            is_hidden_sector=is_hidden_sector,
        )
    except _ParseError:
        clamped_sector = max(1, min(8, one_based_sector_number))
        return FtlRunState(
            ship_blueprint_id=player_ship_blueprint_id,
            ship_class=ship_class,
            ship_type=ship_type,
            ship_name=resolved_ship_name,
            sector_number=clamped_sector,
            sector_name=fallback_sector_name(clamped_sector),
            difficulty=difficulty,
            dlc_enabled=dlc_enabled,
            beacons_explored=beacons_explored,
            ships_defeated=ships_defeated,
            sector_tree_seed=0,
            is_hidden_sector=False,
        )


def parse_continue_sav(path: str | Path) -> FtlRunState:
    """Read and parse an FTL ``continue.sav`` file from disk."""
    data = Path(path).read_bytes()
    return parse_continue_sav_bytes(data)
