<div align="center">

# FTL: Faster Than Light — Discord Rich Presence

Show your live **FTL** ship, sector progress, difficulty, and full-run timer on Discord for Linux and Windows.

![Platform](https://img.shields.io/badge/platform-Linux%20%7C%20Windows-blue?style=flat-square)
![Zero Dependencies](https://img.shields.io/badge/dependencies-none%20(built--in%20Python%203)-3776AB?style=flat-square)

<table>
  <tr>
    <td align="center" colspan="2"><img src="assets/preview_menu.png" alt="FTL Discord Rich Presence in Main Menu / Hangar" width="320" /><br /><sub><b>Main Menu</b></sub></td>
  </tr>
  <tr>
    <td align="center"><img src="assets/preview_ingame_classic.png" alt="FTL Discord Rich Presence in an active run — Ship Badge style" width="320" /><br /><sub><b>In Run — Ship Badge</b> (<code>--ship-badge</code>, default)</sub></td>
    <td align="center"><img src="assets/preview_ingame.png" alt="FTL Discord Rich Presence in an active run — Ship Banner style" width="320" /><br /><sub><b>In Run — Ship Banner</b> (<code>--ship-banner</code>)</sub></td>
  </tr>
</table>

</div>

## What It Shows

- **Your ship & layout** — displays your current cruiser (`Kestrel Type A`, `Engi Type C`, etc.) with custom faction-matched FTL starfield artwork for all 28 vanilla & AE ships (unknown modded ships fall back to the FTL logo). Choose between **Ship Badge** (classic FTL logo as the main image with your ship as the small corner icon) or **Ship Banner** (ship artwork as the main image).
- **Sector & difficulty** — live sector name, progress out of 8, and difficulty (e.g. `Civilian Sector (1/8) | Normal`).
- **Full-run timer** — counts from the start of your run all the way through every sector until victory, death, or a new run (not per-sector; in the main menu it shows time since launch).
- **View on Steam** button so friends can jump straight to the game page.
- **Zero dependencies & mod-safe** — uses only built-in Python 3 with no extra packages to install, and works automatically on Windows, Steam Proton, and native Linux (standard Discord, Flatpak, Vesktop, Equibop, and Snap).

## Install (Linux)

Choose your preferred in-run image style when running `install.sh` (you can re-run anytime to switch):

- **`--ship-badge`** *(default)* — keeps the classic FTL logo as the large image and shows your ship as the small corner icon.
- **`--ship-banner`** — your current ship fills the large Discord image.

### Option 1: Background service

Runs quietly in the background and activates automatically whenever you launch FTL.

```bash
git clone https://github.com/husakki/ftl-discord-rich-presence.git
cd ftl-discord-rich-presence

# Ship Badge (default)
./install.sh --ship-badge

# Ship Banner
./install.sh --ship-banner
```

### Option 2: Steam Launch Option (no background service)

Runs only while FTL is open and exits immediately when you close the game.

```bash
git clone https://github.com/husakki/ftl-discord-rich-presence.git
cd ftl-discord-rich-presence

# Ship Badge (default)
./install.sh --no-service --ship-badge

# Ship Banner
./install.sh --no-service --ship-banner
```

Then set FTL's Steam Launch Options (**Right-click FTL → Properties → Launch Options**) to:

```text
~/.local/bin/ftl-discord-rpc --wrap -- %command%
```

## Uninstall (Linux)

```bash
./install.sh --uninstall
```

## Install (Windows)

Requires [Python 3](https://www.python.org/downloads/) (plain `.pyw` launcher — no unsigned `.exe` SmartScreen prompts).

### Option 1: Background startup shortcut

Runs silently in the background via `pythonw.exe` and activates automatically whenever you launch FTL.

```powershell
git clone https://github.com/husakki/ftl-discord-rich-presence.git
cd ftl-discord-rich-presence

# Ship Badge (default)
powershell -ExecutionPolicy Bypass -File .\install.ps1 -ShipBadge

# Ship Banner
powershell -ExecutionPolicy Bypass -File .\install.ps1 -ShipBanner
```

### Option 2: Steam Launch Option (no background service)

Runs only while FTL is open and exits immediately when you close the game.

```powershell
powershell -ExecutionPolicy Bypass -File .\install.ps1 -NoService -ShipBadge
```

Then copy the printed command into FTL's Steam Launch Options (**Right-click FTL → Properties → Launch Options**), e.g.:

```text
"C:\Path\To\pythonw.exe" "C:\Path\To\ftl-discord-rich-presence\ftl-discord-rpc.pyw" --wrap -- %command%
```

### Uninstall (Windows)

```powershell
powershell -ExecutionPolicy Bypass -File .\install.ps1 -Uninstall
```

## Ship Artwork

All **28 vanilla + AE cruisers** are bundled in `assets/ships/` on faction-matched FTL starfield backgrounds:

<div align="center">
<table>
  <tr>
    <td align="center"><img src="assets/ships/PLAYER_SHIP_HARD.png" alt="Kestrel Type A" width="96" /><br /><sub>Kestrel A</sub></td>
    <td align="center"><img src="assets/ships/PLAYER_SHIP_HARD_2.png" alt="Kestrel Type B" width="96" /><br /><sub>Kestrel B</sub></td>
    <td align="center"><img src="assets/ships/PLAYER_SHIP_CIRCLE.png" alt="Engi Type A" width="96" /><br /><sub>Engi A</sub></td>
  </tr>
  <tr>
    <td align="center"><img src="assets/ships/PLAYER_SHIP_ENERGY.png" alt="Zoltan Type A" width="96" /><br /><sub>Zoltan A</sub></td>
    <td align="center"><img src="assets/ships/PLAYER_SHIP_MANTIS.png" alt="Mantis Type A" width="96" /><br /><sub>Mantis A</sub></td>
    <td align="center"><img src="assets/ships/PLAYER_SHIP_ROCK.png" alt="Rock Type A" width="96" /><br /><sub>Rock A</sub></td>
  </tr>
  <tr>
    <td align="center"><img src="assets/ships/PLAYER_SHIP_STEALTH.png" alt="Stealth Type A" width="96" /><br /><sub>Stealth A</sub></td>
    <td align="center"><img src="assets/ships/PLAYER_SHIP_ANAEROBIC.png" alt="Lanius Type A" width="96" /><br /><sub>Lanius A</sub></td>
    <td align="center"><img src="assets/ships/PLAYER_SHIP_CRYSTAL.png" alt="Crystal Type A" width="96" /><br /><sub>Crystal A</sub></td>
  </tr>
</table>
</div>

## FAQ / Good to Know

- **Does it touch game files or memory?** No — it only reads FTL's `continue.sav` file when the game saves at beacons, so it won't interfere with mods or require downgrading FTL.
- **Standalone Windows `.exe`?** Plain Python (`.pyw`) is recommended to avoid Windows SmartScreen / AV false positives. Tagged releases also attach a PyInstaller `--onedir` zip built via GitHub Actions.

<details>
<summary><b>Optional configuration (only needed for custom setups)</b></summary>

Most players don't need any config. Create `~/.config/ftl-rpc/config.json` (Linux) or `%APPDATA%\ftl-rpc\config.json` (Windows) only if your save file is in a custom non-Steam folder or you want to change the poll rate or Discord app ID:

```json
{
  "save_path": "/path/to/FasterThanLight/continue.sav",
  "poll_interval": 2.0,
  "client_id": "363414030188150801",
  "icon_style": "ship-badge"
}
```

Valid `icon_style` values: `"ship-badge"` (default) or `"ship-banner"` (also configurable via `FTL_ICON_STYLE` or `--icon-style`).

Useful commands for troubleshooting:

```bash
systemctl --user status ftl-discord-rpc.service      # Check service status
journalctl --user -u ftl-discord-rpc.service -f      # Follow live logs
ftl-discord-rpc --once --dry-run                     # Print current payload without Discord
```

</details>
