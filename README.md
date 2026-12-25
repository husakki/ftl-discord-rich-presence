# FTL: Faster Than Light — Discord Rich Presence (Linux)

Zero-dependency Python 3 daemon that shows your live **FTL: Faster Than Light** ship, sector (`N/8`), difficulty/AE mode, elapsed run timer, and a **View on Steam** button in Discord on Linux (Steam Proton & native Linux).

## How It Works (Mod-Safe)

- **Zero game hooks or memory patching**: FTL writes `continue.sav` on every beacon jump, sector transition, and Save & Quit, and deletes it on death/victory/new game.
- **Compatible with cosmetic/QoL mods**: Because `.ftl` mods only patch game assets/XML and this daemon only reads `continue.sav` + `/proc`, it works safely alongside standard mods and Proton (`FTLGame.exe`) without needing Hyperspace or downgrading FTL.
- **Pure Python 3 stdlib**: Talks directly to Discord's local Unix IPC socket (`/run/user/$UID/discord-ipc-*`, Flatpak, Vesktop, Equibop, Snap, `/tmp`) with no external `pip` packages or virtualenvs required.

### Discord Presence Layout

- **Title**: `FTL: Faster Than Light`
- **Line 2 (`details`)**: `<Ship> Type <Layout>` (e.g. `Kestrel Type B`)
- **Line 3 (`state`)**: `<Sector Name> (<N>/8) | <Difficulty>` (e.g. `Civilian Sector (1/8) | Normal`)
- **Images (in-run)**: Per-ship hull sprite (all 28 vanilla + AE cruisers, bundled in `assets/ships/` and hosted via GitHub raw URLs as 512×512 PNGs composited on faction-matched FTL starfield backgrounds) as the large image (hover: `<Ship> Type <Layout> — <Ship Name> (<Difficulty> • AE)`), with no small badge. Unknown modded ships fall back to the FTL logo as the large image.
- **Timer**: Elapsed run time (resets on new run or FTL launch)
- **Button**: `View on Steam`
- **Main Menu / Hangar** (FTL running, no `continue.sav`): `In Hangar / Main Menu` / `Preparing for launch` with the FTL logo as the large image (no small badge).

## Install

```bash
git clone https://github.com/husakki/ftl-discord-rich-presence.git
cd ftl-discord-rich-presence
./install.sh
```

This symlinks `ftl-discord-rpc` into `~/.local/bin/ftl-discord-rpc`, installs `~/.config/systemd/user/ftl-discord-rpc.service`, and enables/starts the user service.

Check status or logs:

```bash
systemctl --user status ftl-discord-rpc.service
journalctl --user -u ftl-discord-rpc.service -f
```

## Uninstall

```bash
./install.sh --uninstall
```

## CLI Usage

```bash
ftl-discord-rpc --test-save /path/to/continue.sav   # Parse save and print JSON payload
ftl-discord-rpc --once --dry-run                    # Single poll, print payload without Discord IPC
ftl-discord-rpc --debug                             # Run foreground with verbose logging
```

## Configuration

Optional config file: `~/.config/ftl-rpc/config.json`

```json
{
  "client_id": "363414030188150801",
  "save_path": "/path/to/steamapps/compatdata/212680/pfx/drive_c/users/steamuser/Documents/My Games/FasterThanLight/continue.sav",
  "steam_url": "https://store.steampowered.com/app/212680/FTL_Faster_Than_Light/",
  "button_label": "View on Steam",
  "large_image": "https://cdn.discordapp.com/app-icons/363414030188150801/6bb701757ad6232284893750cb3c5d08.png?size=512",
  "poll_interval": 2.0
}
```

Precedence: environment variables (`FTL_DISCORD_CLIENT_ID`, `FTL_SAVE_PATH`) > `~/.config/ftl-rpc/config.json` > built-in defaults & Steam Proton/native save auto-discovery.
