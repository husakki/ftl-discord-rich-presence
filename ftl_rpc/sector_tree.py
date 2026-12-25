"""Deterministic FTL sector tree generator and current-sector resolver.

Implements both FTL RNG engines used across FTL save formats:
- ``Ftl16Random``: FTL 1.6.1+ cross-platform 64-bit LCG (``random_native=False``)
- ``MsRandom``: Windows MSVCRT 32-bit LCG (``random_native=True`` / pre-1.6)

Sector pools and ``minSector`` / ``unique`` rules match ``data/sector_data.xml``
and ``data/text_sectorname.xml`` from FTL 1.6.14 ``ftl.dat``.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol, Sequence


class _RandRNG(Protocol):
    def srand(self, new_seed: int) -> None: ...
    def rand(self) -> int: ...


class Ftl16Random:
    """FTL 1.6.1+ hard-coded 64-bit LCG (``FTLGame.srandom32`` / ``random32``)."""

    _MULT = 6364136223846793005  # (1481765933 << 32) | 1284865837
    _MASK64 = 0xFFFFFFFFFFFFFFFF

    def __init__(self, seed: int = 1) -> None:
        self._seed: int = seed & self._MASK64

    def srand(self, new_seed: int) -> None:
        # Preserve two's complement sign extension for negative signed int32 seeds.
        self._seed = int(new_seed) & self._MASK64

    def rand(self) -> int:
        self._seed = (self._seed * self._MULT + 1) & self._MASK64
        return (self._seed >> 33) & 0x7FFFFFFF


class MsRandom:
    """Windows MSVCRT ``srand()`` / ``rand()`` LCG."""

    def __init__(self, seed: int = 1) -> None:
        self._seed: int = seed & 0xFFFFFFFF

    def srand(self, new_seed: int) -> None:
        self._seed = int(new_seed) & 0xFFFFFFFF

    def rand(self) -> int:
        self._seed = (self._seed * 214013 + 2531011) & 0x7FFFFFFF
        return (self._seed >> 16) & 0x7FFF


@dataclass(frozen=True)
class _SectorDef:
    sector_id: str
    title_list: tuple[str, ...]
    min_sector: int
    unique: bool


@dataclass(frozen=True)
class SectorDot:
    """A single node in the 8-column FTL sector map."""

    sector_type: str  # "CIVILIAN", "HOSTILE", "NEBULA"
    sector_id: str
    title: str


# Exact definitions from FTL 1.6.14 data/sector_data.xml + data/text_sectorname.xml.
_CIVILIAN_SECTORS: tuple[_SectorDef, ...] = (
    _SectorDef("CIVILIAN_SECTOR", ("Civilian Sector",), 0, False),
    _SectorDef("ENGI_SECTOR", ("Engi Controlled Sector",), 0, False),
    _SectorDef("ENGI_HOME", ("Engi Homeworlds",), 2, True),
    _SectorDef("ZOLTAN_SECTOR", ("Zoltan Controlled Sector",), 1, False),
    _SectorDef("ZOLTAN_HOME", ("Zoltan Homeworlds",), 2, True),
)

_HOSTILE_SECTORS_BASE: tuple[_SectorDef, ...] = (
    _SectorDef("REBEL_SECTOR", ("Rebel Controlled Sector",), 0, False),
    _SectorDef("REBEL_SECTOR_MINIBOSS", ("Rebel Stronghold",), 4, True),
    _SectorDef("PIRATE_SECTOR", ("Pirate Controlled Sector",), 0, False),
    _SectorDef("MANTIS_SECTOR", ("Mantis Controlled Sector",), 0, False),
    _SectorDef("MANTIS_HOME", ("Mantis Homeworlds",), 2, True),
    _SectorDef("ROCK_SECTOR", ("Rock Controlled Sector",), 1, False),
    _SectorDef("ROCK_HOME", ("Rock Homeworlds",), 4, True),
)

_HOSTILE_SECTORS_DLC: tuple[_SectorDef, ...] = (
    *_HOSTILE_SECTORS_BASE,
    _SectorDef("LANIUS_SECTOR", ("Abandoned Sector",), 1, False),
)

_NEBULA_SECTORS: tuple[_SectorDef, ...] = (
    _SectorDef("NEBULA_SECTOR", ("Uncharted Nebula",), 0, False),
    _SectorDef("SLUG_HOME", ("Slug Home Nebula",), 3, True),
    _SectorDef("SLUG_SECTOR", ("Slug Controlled Nebula",), 3, False),
)


def _random_sector_type(rng: _RandRNG) -> str:
    n = rng.rand() % 10
    if n <= 1:
        return "NEBULA"
    if n > 5:
        return "HOSTILE"
    return "CIVILIAN"


def _random_column_size(rng: _RandRNG, column: int, prev_size: int) -> int:
    while True:
        size = (rng.rand() % 3) + 2
        if size != prev_size:
            break
    if column == 1:
        return 2
    return size


def _make_rng(random_native: bool) -> _RandRNG:
    return MsRandom() if random_native else Ftl16Random()


def generate_sector_tree(
    sector_tree_seed: int,
    dlc_enabled: bool,
    random_native: bool = False,
) -> list[list[SectorDot]]:
    """Generate the 8-column FTL sector tree for a given seed and RNG mode."""
    rng = _make_rng(random_native)
    rng.srand(sector_tree_seed)

    pools: dict[str, tuple[_SectorDef, ...]] = {
        "CIVILIAN": _CIVILIAN_SECTORS,
        "HOSTILE": _HOSTILE_SECTORS_DLC if dlc_enabled else _HOSTILE_SECTORS_BASE,
        "NEBULA": _NEBULA_SECTORS,
    }

    existing_unique_ids: set[str] = set()
    columns: list[list[SectorDot]] = []
    col_size = 0

    for col in range(8):
        if col == 0:
            _random_sector_type(rng)  # Consumed and discarded by FTL.
            columns.append([SectorDot("CIVILIAN", "CIVILIAN_SECTOR", "Civilian Sector")])
        elif col == 7:
            _random_sector_type(rng)  # Consumed and discarded by FTL.
            columns.append([SectorDot("HOSTILE", "FINAL", "The Last Stand")])
        else:
            col_size = _random_column_size(rng, col, col_size)
            sector_types = [_random_sector_type(rng) for _ in range(col_size)]
            col_dots: list[SectorDot] = []

            for stype in sector_types:
                candidates = [
                    s
                    for s in pools[stype]
                    if s.min_sector <= col and s.sector_id not in existing_unique_ids
                ]
                sector = candidates[rng.rand() % len(candidates)]
                if sector.unique:
                    existing_unique_ids.add(sector.sector_id)
                title = sector.title_list[rng.rand() % len(sector.title_list)]
                col_dots.append(SectorDot(stype, sector.sector_id, title))

            columns.append(col_dots)

    return columns


def _count_dots(columns: Sequence[Sequence[SectorDot]]) -> int:
    return sum(len(col) for col in columns)


def fallback_sector_name(one_based_sector: int) -> str:
    """Return a safe fallback sector title from a 1-based sector number (1..8)."""
    if one_based_sector == 1:
        return "Civilian Sector"
    if one_based_sector == 8:
        return "The Last Stand"
    return "Sector"


def resolve_sector_name(
    sector_tree_seed: int,
    sector_visitation: Sequence[bool],
    sector_number: int,
    dlc_enabled: bool,
    random_native: bool = False,
    is_hidden_crystal_worlds: bool = False,
) -> str:
    """Resolve the current sector title from save-file sector tree fields.

    Args:
        sector_tree_seed: ``sectorTreeSeed`` from ``continue.sav``.
        sector_visitation: Flat bool list matching columns top-to-bottom.
        sector_number: 0-based current sector index (0..7).
        dlc_enabled: Whether Advanced Edition content is enabled.
        random_native: ``randomNative`` flag from format-11 header (``True`` for pre-1.6).
        is_hidden_crystal_worlds: ``sectorIsHiddenCrystalWorlds`` flag.
    """
    if is_hidden_crystal_worlds:
        return "Hidden Crystal Worlds"
    if sector_number == 0:
        return "Civilian Sector"
    if sector_number == 7:
        return "The Last Stand"
    if not (0 <= sector_number < 8):
        return fallback_sector_name(sector_number + 1)

    columns = generate_sector_tree(sector_tree_seed, dlc_enabled, random_native=random_native)

    # Sanity-check dot count against visitation list length; if mismatched, try alternate RNG.
    if sector_visitation and _count_dots(columns) != len(sector_visitation):
        alt_columns = generate_sector_tree(
            sector_tree_seed, dlc_enabled, random_native=not random_native
        )
        if _count_dots(alt_columns) == len(sector_visitation):
            columns = alt_columns

    if not sector_visitation or _count_dots(columns) != len(sector_visitation):
        return fallback_sector_name(sector_number + 1)

    offset = sum(len(columns[c]) for c in range(sector_number))
    col_dots = columns[sector_number]
    for row, dot in enumerate(col_dots):
        if sector_visitation[offset + row]:
            return dot.title

    return fallback_sector_name(sector_number + 1)
