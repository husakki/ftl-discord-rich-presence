"""Unit tests for ftl_rpc.ships, ftl_rpc.sector_tree, and ftl_rpc.ftl_save."""

from __future__ import annotations

import os
from pathlib import Path
import struct
import tempfile
import unittest

from ftl_rpc.ftl_save import FtlRunState, parse_continue_sav, parse_continue_sav_bytes
from ftl_rpc.sector_tree import (
    Ftl16Random,
    MsRandom,
    generate_sector_tree,
    resolve_sector_name,
)
from ftl_rpc.ships import (
    SHIP_IMAGE_URLS,
    SHIPS,
    get_ship_image_url,
    get_ship_layout,
    resolve_ship,
)


def _pack_int(val: int) -> bytes:
    return struct.pack("<i", val)


def _pack_bool(val: bool) -> bytes:
    return _pack_int(1 if val else 0)


def _pack_str(text: str, encoding: str = "utf-8") -> bytes:
    raw = text.encode(encoding)
    return _pack_int(len(raw)) + raw


def _build_synthetic_save(
    *,
    file_format: int = 11,
    random_native: bool = False,
    dlc_enabled: bool = True,
    difficulty: int = 1,
    ships_defeated: int = 12,
    beacons_explored: int = 34,
    ship_blueprint_id: str = "PLAYER_SHIP_HARD",
    ship_name: str = "The Kestrel",
    sector_tree_seed: int = 42424242,
    sector_number_zero: int = 3,
    is_hidden_crystal: bool = False,
    visitation_row: int = 0,
    include_crystal_crew: bool = False,
    include_extended_systems: bool = False,
    include_breaches_and_crystals: bool = False,
    weapons: tuple[str, ...] = ("LASER_BURST_3", "MISSILES_2_PLAYER"),
    drones: tuple[str, ...] = (),
    augments: tuple[str, ...] = ("SCRAP_COLLECTOR",),
    cargo: tuple[str, ...] = ("ION_STUN",),
) -> tuple[bytes, str]:
    """Build a valid binary FTL save and return ``(raw_bytes, expected_sector_name)``."""
    encoding = "utf-8" if file_format >= 11 else "cp1252"
    ae_format = file_format in (7, 8, 9, 11)
    mastery_format = file_format in (8, 9, 11)
    eff_random_native = random_native if file_format == 11 else True

    columns = generate_sector_tree(
        sector_tree_seed, dlc_enabled=dlc_enabled, random_native=eff_random_native
    )
    visitation: list[bool] = []
    expected_title = "Civilian Sector"
    for c, col_dots in enumerate(columns):
        for r, dot in enumerate(col_dots):
            visited = False
            if c <= sector_number_zero:
                target_row = min(visitation_row, len(col_dots) - 1) if c == sector_number_zero else 0
                if r == target_row:
                    visited = True
                    if c == sector_number_zero:
                        expected_title = dot.title
            visitation.append(visited)
    if is_hidden_crystal:
        expected_title = "Hidden Crystal Worlds"

    out = bytearray()
    out += _pack_int(file_format)
    if file_format == 11:
        out += _pack_bool(random_native)
    if ae_format:
        out += _pack_bool(dlc_enabled)

    out += _pack_int(difficulty)
    out += _pack_int(ships_defeated)
    out += _pack_int(beacons_explored)
    out += _pack_int(500)  # scrapCollected
    out += _pack_int(4)    # crewHired
    out += _pack_str(ship_name, encoding)
    out += _pack_str(ship_blueprint_id, encoding)
    out += _pack_int(sector_number_zero + 1)  # oneBasedSectorNumber
    out += _pack_int(0)  # unknownBeta

    # stateVars
    out += _pack_int(2)
    out += _pack_str("higho2", encoding) + _pack_int(1)
    out += _pack_str("store_visited", encoding) + _pack_int(3)

    # playerShipState
    out += _pack_str(ship_blueprint_id, encoding)
    out += _pack_str(ship_name, encoding)
    out += _pack_str("kestral", encoding)

    # startingCrew
    out += _pack_int(1)
    out += _pack_str("human", encoding) + _pack_str("Jax", encoding)

    if ae_format:
        out += _pack_bool(False)  # hostile
        out += _pack_int(85000)   # jumpChargeTicks
        out += _pack_bool(False)  # jumping
        out += _pack_int(0)       # jumpAnimTicks

    # hull, fuel, droneParts, missiles, scrap
    out += _pack_int(28) + _pack_int(12) + _pack_int(3) + _pack_int(6) + _pack_int(75)

    # crew
    crew_members = [("Jax", "human")]
    if include_crystal_crew:
        crew_members.append(("Ruwen", "crystal"))
    out += _pack_int(len(crew_members))
    for cname, race in crew_members:
        out += _pack_str(cname, encoding)
        out += _pack_str(race, encoding)
        out += b"".join(_pack_int(0) for _ in range(7))  # enemyBoarding..playerCtrl
        if ae_format:
            out += _pack_int(0) + _pack_int(-1)  # cloneReady, deathOrder
            out += _pack_int(2) + _pack_int(0) + _pack_int(1)  # spriteTintIndices
            out += _pack_int(0) + _pack_int(0) + _pack_int(0)  # mindCtrl, savedRoomSq, savedRoomId
        out += b"".join(_pack_int(0) for _ in range(12))  # skills + male + stats
        if ae_format:
            out += b"".join(_pack_int(0) for _ in range(6))  # stun..universalDeathCount
            if mastery_format:
                out += b"".join(_pack_int(0) for _ in range(12))
            out += _pack_bool(False)  # unknownNu
            out += b"".join(_pack_int(0) for _ in range(7))  # teleportAnim
            out += _pack_bool(False)  # unknownPhi
            if race == "crystal":
                out += _pack_int(1000) + _pack_int(50000) + _pack_int(0)

    # reservePowerCapacity + systems
    out += _pack_int(8)
    sys_count = 16 if ae_format else 12
    # Default: shields(0)=2, engines(1)=2, oxygen(2)=1, weapons(3)=3, medbay(5)=1, pilot(6)=1
    caps = [2, 2, 1, 3, 0, 1, 1, 1, 1, 0, 0, 0]
    if ae_format:
        caps += [0, 0, 0, 0]
        if include_extended_systems:
            caps[10] = 1  # CLOAKING
            caps[12] = 2  # BATTERY
            caps[13] = 1  # CLONEBAY
    for cap in caps[:sys_count]:
        out += _pack_int(cap)
        if cap > 0:
            out += b"".join(_pack_int(0) for _ in range(6))
            if ae_format:
                out += b"".join(_pack_int(0) for _ in range(6))

    if ae_format:
        if caps[13] > 0:  # CLONEBAY
            out += b"".join(_pack_int(0) for _ in range(3))
        if caps[12] > 0:  # BATTERY
            out += b"".join(_pack_int(0) for _ in range(3))
        # SHIELDS extended info always present
        out += b"".join(_pack_int(0) for _ in range(12))
        if caps[10] > 0:  # CLOAKING
            out += b"".join(_pack_int(0) for _ in range(4))

    # rooms
    layout = get_ship_layout(ship_blueprint_id)
    assert layout is not None
    room_squares, door_count = layout
    for sq in room_squares:
        out += _pack_int(100)  # oxygen
        out += b"".join(_pack_int(0) for _ in range(sq * 3))
        if ae_format:
            out += _pack_int(0)  # stationSquare
            out += _pack_int(4)  # stationDirection = NONE

    # breaches
    if include_breaches_and_crystals:
        out += _pack_int(2)
        out += _pack_int(1) + _pack_int(2) + _pack_int(50)
        out += _pack_int(3) + _pack_int(4) + _pack_int(100)
    else:
        out += _pack_int(0)

    # doors
    door_ints = 7 if ae_format else 2
    out += b"".join(_pack_int(0) for _ in range(door_count * door_ints))

    if ae_format:
        out += _pack_int(0)  # cloakAnimTicks

    if mastery_format:
        if include_breaches_and_crystals:
            out += _pack_int(1)
            out += b"".join(_pack_int(0) for _ in range(12))
        else:
            out += _pack_int(0)

    # weapons
    out += _pack_int(len(weapons))
    for wid in weapons:
        out += _pack_str(wid, encoding)
        out += _pack_bool(True)
        if file_format == 2:
            out += _pack_int(0)

    # drones
    out += _pack_int(len(drones))
    for did in drones:
        out += _pack_str(did, encoding)
        out += b"".join(_pack_int(0) for _ in range(7))

    # augments
    out += _pack_int(len(augments))
    for aug in augments:
        out += _pack_str(aug, encoding)

    # cargo
    out += _pack_int(len(cargo))
    for item in cargo:
        out += _pack_str(item, encoding)

    # sector tree & fleet state
    out += _pack_int(sector_tree_seed)
    out += _pack_int(987654321)  # sectorLayoutSeed
    out += _pack_int(-500)       # rebelFleetOffset
    out += _pack_int(100)        # rebelFleetFudge
    out += _pack_int(0)          # rebelPursuitMod

    if ae_format:
        out += _pack_int(5)                     # currentBeaconId
        out += _pack_bool(False)                # waiting
        out += _pack_int(0)                     # waitEventSeed
        out += _pack_str("", encoding)          # unknownEpsilon
        out += b"".join(_pack_int(0) for _ in range(6))
    else:
        out += b"".join(_pack_int(0) for _ in range(4))

    # sectorVisitation
    out += _pack_int(len(visitation))
    for visited in visitation:
        out += _pack_bool(visited)

    # sectorNumber (0-based) & sectorIsHiddenCrystalWorlds
    out += _pack_int(sector_number_zero)
    out += _pack_bool(is_hidden_crystal)

    return bytes(out), expected_title


class TestShips(unittest.TestCase):
    def test_all_28_vanilla_and_ae_ships_present(self) -> None:
        self.assertEqual(len(SHIPS), 28)
        for bp_id, info in SHIPS.items():
            self.assertIn(info.ship_type, ("A", "B", "C"), bp_id)
            self.assertTrue(info.ship_class, bp_id)
            self.assertTrue(info.default_name, bp_id)
            self.assertGreater(len(info.room_squares), 0, bp_id)
            self.assertTrue(all(sq in (2, 4) for sq in info.room_squares), bp_id)
            self.assertGreater(info.door_count, 0, bp_id)

    def test_resolve_known_ships_and_custom_name(self) -> None:
        self.assertEqual(
            resolve_ship("PLAYER_SHIP_HARD", "The Kestrel"),
            ("Kestrel Cruiser", "A", "The Kestrel"),
        )
        self.assertEqual(
            resolve_ship("PLAYER_SHIP_HARD_2", "Custom Name"),
            ("Kestrel Cruiser", "B", "Custom Name"),
        )
        self.assertEqual(
            resolve_ship("PLAYER_SHIP_STEALTH_3", ""),
            ("Stealth Cruiser", "C", "Simo-H"),
        )
        self.assertEqual(
            resolve_ship("PLAYER_SHIP_ANAEROBIC_2", ""),
            ("Lanius Cruiser", "B", "The Shrike"),
        )
        self.assertEqual(
            resolve_ship("PLAYER_SHIP_CRYSTAL_2", ""),
            ("Crystal Cruiser", "B", "Carnelian"),
        )

    def test_ship_image_urls_cover_all_28_ships(self) -> None:
        self.assertEqual(len(SHIP_IMAGE_URLS), 28)
        self.assertEqual(set(SHIP_IMAGE_URLS.keys()), set(SHIPS.keys()))
        urls = list(SHIP_IMAGE_URLS.values())
        self.assertEqual(len(set(urls)), 28)
        for bp_id, url in SHIP_IMAGE_URLS.items():
            self.assertTrue(url.startswith("https://"), bp_id)
            self.assertLessEqual(len(url), 256, bp_id)
            self.assertEqual(get_ship_image_url(bp_id), url, bp_id)
        self.assertIsNone(get_ship_image_url("PLAYER_SHIP_MODDED_UNKNOWN"))

    def test_resolve_modded_ship_fallback(self) -> None:
        self.assertEqual(
            resolve_ship("PLAYER_SHIP_MULTIVERSE_MV", "MV Cruiser"),
            ("MV Cruiser", "A", "MV Cruiser"),
        )
        self.assertEqual(
            resolve_ship("PLAYER_SHIP_MULTIVERSE_MV_2", "MV Cruiser B"),
            ("MV Cruiser B", "B", "MV Cruiser B"),
        )
        self.assertEqual(
            resolve_ship("PLAYER_SHIP_MULTIVERSE_MV_3", ""),
            ("Multiverse Mv", "C", "Multiverse Mv"),
        )


class TestSectorTree(unittest.TestCase):
    def test_rng_determinism_and_negative_seeds(self) -> None:
        r1, r2 = Ftl16Random(), Ftl16Random()
        r1.srand(-123456789)
        r2.srand(-123456789)
        seq1 = [r1.rand() for _ in range(10)]
        seq2 = [r2.rand() for _ in range(10)]
        self.assertEqual(seq1, seq2)
        self.assertTrue(all(0 <= v <= 0x7FFFFFFF for v in seq1))

        m1, m2 = MsRandom(), MsRandom()
        m1.srand(29351)
        m2.srand(29351)
        mseq1 = [m1.rand() for _ in range(10)]
        mseq2 = [m2.rand() for _ in range(10)]
        self.assertEqual(mseq1, mseq2)
        self.assertTrue(all(0 <= v <= 0x7FFF for v in mseq1))

    def test_sector_tree_structure_and_endpoints(self) -> None:
        columns = generate_sector_tree(42424242, dlc_enabled=False, random_native=False)
        self.assertEqual(len(columns), 8)
        self.assertEqual(len(columns[0]), 1)
        self.assertEqual(len(columns[1]), 2)
        self.assertEqual(len(columns[7]), 1)
        self.assertTrue(all(2 <= len(c) <= 4 for c in columns[1:7]))
        self.assertEqual(columns[0][0].title, "Civilian Sector")
        self.assertEqual(columns[7][0].title, "The Last Stand")

    def test_resolve_sectors_1_through_8_and_hidden(self) -> None:
        for random_native in (False, True):
            seed = 22297 if random_native else 42424242
            columns = generate_sector_tree(seed, dlc_enabled=True, random_native=random_native)
            for target_col in range(8):
                for target_row, expected_dot in enumerate(columns[target_col]):
                    vis: list[bool] = []
                    for c, col_dots in enumerate(columns):
                        for r in range(len(col_dots)):
                            vis.append(c == target_col and r == target_row)
                    resolved = resolve_sector_name(
                        sector_tree_seed=seed,
                        sector_visitation=vis,
                        sector_number=target_col,
                        dlc_enabled=True,
                        random_native=random_native,
                        is_hidden_crystal_worlds=False,
                    )
                    self.assertEqual(resolved, expected_dot.title)

            # Hidden Crystal Worlds overrides any sector number
            self.assertEqual(
                resolve_sector_name(
                    sector_tree_seed=seed,
                    sector_visitation=[True],
                    sector_number=5,
                    dlc_enabled=True,
                    random_native=random_native,
                    is_hidden_crystal_worlds=True,
                ),
                "Hidden Crystal Worlds",
            )

    def test_unique_sectors_never_duplicated_and_dlc_controls_lanius(self) -> None:
        unique_ids = {
            "ENGI_HOME",
            "ZOLTAN_HOME",
            "REBEL_SECTOR_MINIBOSS",
            "MANTIS_HOME",
            "ROCK_HOME",
            "SLUG_HOME",
        }
        saw_lanius_dlc = False
        for seed in range(1, 80):
            cols_no_dlc = generate_sector_tree(seed, dlc_enabled=False, random_native=False)
            seen_unique: set[str] = set()
            for col in cols_no_dlc:
                for dot in col:
                    self.assertNotEqual(dot.sector_id, "LANIUS_SECTOR")
                    if dot.sector_id in unique_ids:
                        self.assertNotIn(dot.sector_id, seen_unique)
                        seen_unique.add(dot.sector_id)

            cols_dlc = generate_sector_tree(seed, dlc_enabled=True, random_native=False)
            for col in cols_dlc:
                for dot in col:
                    if dot.sector_id == "LANIUS_SECTOR":
                        saw_lanius_dlc = True
        self.assertTrue(saw_lanius_dlc, "Expected Abandoned Sector to appear with dlc_enabled=True")


class TestFtlSaveParser(unittest.TestCase):
    def test_synthetic_format_11_full_parse(self) -> None:
        raw, expected_sector = _build_synthetic_save(
            file_format=11,
            random_native=False,
            dlc_enabled=True,
            difficulty=2,
            ships_defeated=19,
            beacons_explored=42,
            ship_blueprint_id="PLAYER_SHIP_CRYSTAL_2",
            ship_name="Carnelian",
            sector_tree_seed=5551234,
            sector_number_zero=4,
            visitation_row=1,
            include_crystal_crew=True,
            include_extended_systems=True,
            include_breaches_and_crystals=True,
            drones=("COMBAT_1", "DEFENSE_1"),
        )
        state = parse_continue_sav_bytes(raw)
        self.assertEqual(
            state,
            FtlRunState(
                ship_blueprint_id="PLAYER_SHIP_CRYSTAL_2",
                ship_class="Crystal Cruiser",
                ship_type="B",
                ship_name="Carnelian",
                sector_number=5,
                sector_name=expected_sector,
                difficulty="Hard",
                dlc_enabled=True,
                beacons_explored=42,
                ships_defeated=19,
                sector_tree_seed=5551234,
                is_hidden_sector=False,
            ),
        )

    def test_synthetic_format_11_hidden_crystal_sector(self) -> None:
        raw, expected_sector = _build_synthetic_save(
            file_format=11,
            ship_blueprint_id="PLAYER_SHIP_ROCK_3",
            ship_name="Tektite",
            sector_number_zero=5,
            is_hidden_crystal=True,
        )
        state = parse_continue_sav_bytes(raw)
        self.assertEqual(expected_sector, "Hidden Crystal Worlds")
        self.assertEqual(state.sector_number, 6)
        self.assertEqual(state.sector_name, "Hidden Crystal Worlds")
        self.assertTrue(state.is_hidden_sector)
        self.assertEqual(state.ship_class, "Rock Cruiser")
        self.assertEqual(state.ship_type, "C")

    def test_synthetic_format_9_native_rng(self) -> None:
        raw, expected_sector = _build_synthetic_save(
            file_format=9,
            dlc_enabled=True,
            difficulty=0,
            ship_blueprint_id="PLAYER_SHIP_FED_2",
            ship_name="Nisos",
            sector_tree_seed=22297,
            sector_number_zero=2,
            include_extended_systems=True,
        )
        with tempfile.TemporaryDirectory() as tmpdir:
            sav_path = Path(tmpdir) / "continue.sav"
            sav_path.write_bytes(raw)
            state = parse_continue_sav(sav_path)

        self.assertEqual(state.ship_class, "Federation Cruiser")
        self.assertEqual(state.ship_type, "B")
        self.assertEqual(state.difficulty, "Easy")
        self.assertEqual(state.sector_number, 3)
        self.assertEqual(state.sector_name, expected_sector)
        self.assertEqual(state.sector_tree_seed, 22297)

    def test_optional_env_save_on_disk(self) -> None:
        env_save = os.environ.get("FTL_TEST_SAVE")
        if not env_save:
            self.skipTest("FTL_TEST_SAVE not set")
        save_path = Path(env_save).expanduser()
        if not save_path.is_file():
            self.skipTest(f"FTL_TEST_SAVE file not found: {save_path}")
        state = parse_continue_sav(save_path)
        self.assertTrue(state.ship_blueprint_id)
        self.assertIn(state.ship_type, ("A", "B", "C"))
        self.assertTrue(1 <= state.sector_number <= 8)
        self.assertTrue(state.sector_name)
        self.assertIn(state.difficulty, ("Easy", "Normal", "Hard"))

    def test_graceful_fallback_on_modded_ship_or_truncated_body(self) -> None:
        for one_based, expected_name in ((1, "Civilian Sector"), (4, "Sector"), (8, "The Last Stand")):
            header_only = bytearray()
            header_only += _pack_int(11)
            header_only += _pack_bool(False)
            header_only += _pack_bool(True)
            header_only += _pack_int(1)  # Normal
            header_only += _pack_int(7)  # shipsDefeated
            header_only += _pack_int(20)  # beaconsExplored
            header_only += _pack_int(300)  # scrapCollected
            header_only += _pack_int(2)  # crewHired
            header_only += _pack_str("Starhawk")
            header_only += _pack_str("PLAYER_SHIP_MODDED_2")
            header_only += _pack_int(one_based)
            header_only += _pack_int(0)
            # Truncated immediately after header
            state = parse_continue_sav_bytes(bytes(header_only))
            self.assertEqual(state.ship_blueprint_id, "PLAYER_SHIP_MODDED_2")
            self.assertEqual(state.ship_class, "Starhawk")
            self.assertEqual(state.ship_type, "B")
            self.assertEqual(state.ship_name, "Starhawk")
            self.assertEqual(state.sector_number, one_based)
            self.assertEqual(state.sector_name, expected_name)
            self.assertEqual(state.sector_tree_seed, 0)
            self.assertFalse(state.is_hidden_sector)

    def test_truncated_mid_ship_falls_back_gracefully(self) -> None:
        raw, _ = _build_synthetic_save(sector_number_zero=6)
        truncated = raw[:200]  # valid header, truncated in middle of ship state
        state = parse_continue_sav_bytes(truncated)
        self.assertEqual(state.ship_blueprint_id, "PLAYER_SHIP_HARD")
        self.assertEqual(state.sector_number, 7)
        self.assertEqual(state.sector_name, "Sector")

    def test_corrupt_header_raises_value_error(self) -> None:
        with self.assertRaises(ValueError):
            parse_continue_sav_bytes(b"")
        with self.assertRaises(ValueError):
            parse_continue_sav_bytes(_pack_int(99))
        with self.assertRaises(ValueError):
            parse_continue_sav_bytes(_pack_int(11) + _pack_int(0))


if __name__ == "__main__":
    unittest.main()
