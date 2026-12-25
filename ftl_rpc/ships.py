"""FTL vanilla + Advanced Edition player ship metadata and layout tables."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class ShipInfo:
    """Metadata and binary save-layout geometry for a playable FTL ship."""

    ship_class: str
    ship_type: str  # "A", "B", or "C"
    default_name: str
    room_squares: tuple[int, ...]
    door_count: int


# All 28 playable vanilla + AE ships extracted from FTL 1.6.14 ftl.dat
# (blueprints.xml, dlcBlueprints.xml, dlcBlueprintsOverwrite.xml, layout *.txt).
SHIPS: dict[str, ShipInfo] = {
    # Kestrel Cruiser
    "PLAYER_SHIP_HARD": ShipInfo(
        ship_class="Kestrel Cruiser",
        ship_type="A",
        default_name="The Kestrel",
        room_squares=(2, 4, 2, 2, 4, 4, 2, 4, 4, 2, 4, 2, 2, 2, 4, 2, 2),
        door_count=26,
    ),
    "PLAYER_SHIP_HARD_2": ShipInfo(
        ship_class="Kestrel Cruiser",
        ship_type="B",
        default_name="Red-Tail",
        room_squares=(4, 2, 4, 4, 2, 2, 2, 2, 2, 2, 4, 2, 4, 4, 2),
        door_count=31,
    ),
    "PLAYER_SHIP_HARD_3": ShipInfo(
        ship_class="Kestrel Cruiser",
        ship_type="C",
        default_name="The Swallow",
        room_squares=(2, 2, 4, 2, 2, 4, 4, 2, 2, 4, 2, 2, 4, 2, 2, 2, 2, 2),
        door_count=32,
    ),
    # Engi Cruiser
    "PLAYER_SHIP_CIRCLE": ShipInfo(
        ship_class="Engi Cruiser",
        ship_type="A",
        default_name="The Torus",
        room_squares=(4, 2, 4, 4, 2, 2, 2, 4, 2, 2, 2, 4, 2, 2, 2, 2),
        door_count=22,
    ),
    "PLAYER_SHIP_CIRCLE_2": ShipInfo(
        ship_class="Engi Cruiser",
        ship_type="B",
        default_name="The Vortex",
        room_squares=(4, 2, 2, 2, 2, 2, 2, 4, 2, 2, 2, 2, 2, 2),
        door_count=21,
    ),
    "PLAYER_SHIP_CIRCLE_3": ShipInfo(
        ship_class="Engi Cruiser",
        ship_type="C",
        default_name="Tetragon",
        room_squares=(2, 2, 2, 2, 2, 2, 4, 4, 4, 2, 2, 2, 2, 2, 2, 2, 2),
        door_count=23,
    ),
    # Federation Cruiser
    "PLAYER_SHIP_FED": ShipInfo(
        ship_class="Federation Cruiser",
        ship_type="A",
        default_name="The Osprey",
        room_squares=(2, 2, 2, 4, 2, 2, 2, 2, 2, 2, 4, 4, 2, 2, 2, 4, 4, 2),
        door_count=26,
    ),
    "PLAYER_SHIP_FED_2": ShipInfo(
        ship_class="Federation Cruiser",
        ship_type="B",
        default_name="Nisos",
        room_squares=(2, 2, 4, 2, 4, 2, 2, 2, 2, 2, 2, 2, 2, 2, 4, 4, 2, 2),
        door_count=26,
    ),
    "PLAYER_SHIP_FED_3": ShipInfo(
        ship_class="Federation Cruiser",
        ship_type="C",
        default_name="The Fregatidae",
        room_squares=(2, 4, 2, 2, 2, 2, 2, 2, 2, 4, 2, 4, 2, 2, 2, 4, 2, 2, 2),
        door_count=33,
    ),
    # Zoltan Cruiser
    "PLAYER_SHIP_ENERGY": ShipInfo(
        ship_class="Zoltan Cruiser",
        ship_type="A",
        default_name="The Adjudicator",
        room_squares=(2, 2, 2, 2, 2, 2, 2, 2, 4, 2, 2, 2, 2, 4, 4, 4, 4, 2),
        door_count=27,
    ),
    "PLAYER_SHIP_ENERGY_2": ShipInfo(
        ship_class="Zoltan Cruiser",
        ship_type="B",
        default_name="Noether",
        room_squares=(4, 2, 4, 2, 2, 4, 4, 4, 2, 2, 2, 2, 2, 2, 2),
        door_count=23,
    ),
    "PLAYER_SHIP_ENERGY_3": ShipInfo(
        ship_class="Zoltan Cruiser",
        ship_type="C",
        default_name="Cerenkov",
        room_squares=(2, 4, 4, 2, 2, 2, 2, 4, 2, 2, 2, 4, 2, 2, 4, 2, 2, 2),
        door_count=28,
    ),
    # Mantis Cruiser
    "PLAYER_SHIP_MANTIS": ShipInfo(
        ship_class="Mantis Cruiser",
        ship_type="A",
        default_name="The Gila Monster",
        room_squares=(2, 2, 4, 4, 4, 4, 2, 2, 2, 2, 4, 2, 4, 4, 2, 4, 4, 2),
        door_count=25,
    ),
    "PLAYER_SHIP_MANTIS_2": ShipInfo(
        ship_class="Mantis Cruiser",
        ship_type="B",
        default_name="The Basilisk",
        room_squares=(2, 2, 2, 4, 2, 2, 4, 4, 2, 4, 4, 4, 2, 2, 2, 2, 2),
        door_count=29,
    ),
    "PLAYER_SHIP_MANTIS_3": ShipInfo(
        ship_class="Mantis Cruiser",
        ship_type="C",
        default_name="The Theseus",
        room_squares=(4, 4, 4, 4, 2, 2, 4, 2, 2, 2, 2, 2, 4, 4, 2, 4, 4, 4),
        door_count=34,
    ),
    # Slug Cruiser
    "PLAYER_SHIP_JELLY": ShipInfo(
        ship_class="Slug Cruiser",
        ship_type="A",
        default_name="Man of War",
        room_squares=(2, 2, 2, 4, 2, 4, 4, 2, 2, 2, 2, 2, 2, 4, 4),
        door_count=20,
    ),
    "PLAYER_SHIP_JELLY_2": ShipInfo(
        ship_class="Slug Cruiser",
        ship_type="B",
        default_name="The Stormwalker",
        room_squares=(2, 2, 4, 2, 2, 4, 2, 4, 2, 4, 2, 2, 4, 4, 2, 2, 2, 2, 4, 2),
        door_count=32,
    ),
    "PLAYER_SHIP_JELLY_3": ShipInfo(
        ship_class="Slug Cruiser",
        ship_type="C",
        default_name="Ariolimax",
        room_squares=(4, 2, 2, 2, 2, 2, 4, 4, 2, 4, 2, 2, 4, 2, 2, 2),
        door_count=28,
    ),
    # Rock Cruiser
    "PLAYER_SHIP_ROCK": ShipInfo(
        ship_class="Rock Cruiser",
        ship_type="A",
        default_name="Bulwark",
        room_squares=(2, 2, 4, 4, 4, 2, 2, 2, 2, 2, 2, 2, 2, 2, 4, 4, 4, 2),
        door_count=30,
    ),
    "PLAYER_SHIP_ROCK_2": ShipInfo(
        ship_class="Rock Cruiser",
        ship_type="B",
        default_name="Shivan",
        room_squares=(4, 4, 4, 2, 2, 2, 2, 2, 2, 2, 2, 2, 4, 4, 4, 2),
        door_count=21,
    ),
    "PLAYER_SHIP_ROCK_3": ShipInfo(
        ship_class="Rock Cruiser",
        ship_type="C",
        default_name="Tektite",
        room_squares=(4, 2, 2, 2, 2, 2, 2, 2, 4, 2, 2, 2, 4, 2, 2, 2, 2),
        door_count=31,
    ),
    # Stealth Cruiser
    "PLAYER_SHIP_STEALTH": ShipInfo(
        ship_class="Stealth Cruiser",
        ship_type="A",
        default_name="The Nesasio",
        room_squares=(2, 2, 2, 4, 2, 2, 2, 4, 4, 2, 4, 2, 4, 2, 2),
        door_count=21,
    ),
    "PLAYER_SHIP_STEALTH_2": ShipInfo(
        ship_class="Stealth Cruiser",
        ship_type="B",
        default_name="DA-SR 12",
        room_squares=(2, 4, 4, 2, 2, 2, 2, 2, 2, 2, 2, 4, 4, 2, 2),
        door_count=20,
    ),
    "PLAYER_SHIP_STEALTH_3": ShipInfo(
        ship_class="Stealth Cruiser",
        ship_type="C",
        default_name="Simo-H",
        room_squares=(4, 2, 2, 4, 2, 4, 4, 2, 2, 2, 2, 4, 4, 2),
        door_count=23,
    ),
    # Lanius Cruiser (AE)
    "PLAYER_SHIP_ANAEROBIC": ShipInfo(
        ship_class="Lanius Cruiser",
        ship_type="A",
        default_name="Kruos",
        room_squares=(4, 2, 2, 2, 2, 4, 2, 4, 2, 4, 2, 4, 2, 2, 2, 2),
        door_count=26,
    ),
    "PLAYER_SHIP_ANAEROBIC_2": ShipInfo(
        ship_class="Lanius Cruiser",
        ship_type="B",
        default_name="The Shrike",
        room_squares=(2, 2, 4, 2, 4, 2, 2, 4, 4, 2, 4, 4, 2, 4, 2, 2, 2, 2),
        door_count=34,
    ),
    # Crystal Cruiser
    "PLAYER_SHIP_CRYSTAL": ShipInfo(
        ship_class="Crystal Cruiser",
        ship_type="A",
        default_name="Bravais",
        room_squares=(4, 4, 4, 2, 2, 2, 4, 2, 2, 4, 2, 2, 2, 4, 4, 2, 2, 4, 2),
        door_count=31,
    ),
    "PLAYER_SHIP_CRYSTAL_2": ShipInfo(
        ship_class="Crystal Cruiser",
        ship_type="B",
        default_name="Carnelian",
        room_squares=(2, 4, 4, 4, 4, 2, 2, 4, 2, 4, 2, 2, 2, 4, 2, 2),
        door_count=20,
    ),
}

# Non-standard vanilla blueprints (tutorial / legacy easy Kestrel) that share Kestrel A geometry.
_EXTRA_SHIP_LAYOUTS: dict[str, ShipInfo] = {
    "PLAYER_SHIP_TUTORIAL": ShipInfo(
        ship_class="Kestrel Cruiser",
        ship_type="A",
        default_name="The Kestrel",
        room_squares=SHIPS["PLAYER_SHIP_HARD"].room_squares,
        door_count=SHIPS["PLAYER_SHIP_HARD"].door_count,
    ),
    "PLAYER_SHIP_EASY": ShipInfo(
        ship_class="Kestrel Cruiser",
        ship_type="A",
        default_name="The Kestrel",
        room_squares=SHIPS["PLAYER_SHIP_HARD"].room_squares,
        door_count=SHIPS["PLAYER_SHIP_HARD"].door_count,
    ),
}


def resolve_ship(blueprint_id: str, player_ship_name: str = "") -> tuple[str, str, str]:
    """Resolve a ship blueprint ID into ``(ship_class, ship_type, ship_name)``.

    Handles all 28 vanilla + AE ships plus graceful fallback for modded ships
    (``_2`` -> ``"B"``, ``_3`` -> ``"C"``, otherwise ``"A"``).
    """
    info = SHIPS.get(blueprint_id) or _EXTRA_SHIP_LAYOUTS.get(blueprint_id)
    if info is not None:
        return (
            info.ship_class,
            info.ship_type,
            player_ship_name.strip() or info.default_name,
        )

    if blueprint_id.endswith("_2"):
        ship_type = "B"
        base = blueprint_id[:-2]
    elif blueprint_id.endswith("_3"):
        ship_type = "C"
        base = blueprint_id[:-2]
    else:
        ship_type = "A"
        base = blueprint_id

    clean_name = player_ship_name.strip()
    if clean_name:
        return (clean_name, ship_type, clean_name)

    if base.startswith("PLAYER_SHIP_"):
        base = base[len("PLAYER_SHIP_") :]
    humanized = base.replace("_", " ").strip().title() or "Unknown Ship"
    return (humanized, ship_type, humanized)


_SHIP_IMAGE_BASE_URL = (
    "https://raw.githubusercontent.com/husakki/ftl-discord-rich-presence/main/assets/ships"
)

# All 28 vanilla + AE ship hull composites (512x512 PNG on faction-matched FTL starfields).
SHIP_IMAGE_URLS: dict[str, str] = {
    blueprint_id: f"{_SHIP_IMAGE_BASE_URL}/{blueprint_id}.png"
    for blueprint_id in SHIPS
}


def get_ship_image_url(blueprint_id: str) -> str | None:
    """Return the ship hull PNG URL for a known vanilla/AE ship blueprint, or ``None``."""
    return SHIP_IMAGE_URLS.get(blueprint_id)


def get_ship_layout(blueprint_id: str) -> tuple[tuple[int, ...], int] | None:
    """Return ``(room_squares, door_count)`` for a known ship blueprint, or ``None``."""
    info = SHIPS.get(blueprint_id) or _EXTRA_SHIP_LAYOUTS.get(blueprint_id)
    if info is None:
        return None
    return (info.room_squares, info.door_count)
