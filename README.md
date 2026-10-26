# Sleepcast

A bedside MP3 player built on a Raspberry Pi Zero 2 W and a GamePi13 handheld HAT. Browse folders of audio files and play them back over Bluetooth headphones, controlled entirely with the HAT's D-pad and buttons.

## Hardware

- **Raspberry Pi Zero 2 W**
- **GamePi13** — a Waveshare LCD game HAT: 1.3" IPS screen, 240x240 resolution, ST7789 driver chip over SPI, 12 buttons, 3.5mm audio jack + onboard speaker

Only 8 of the HAT's 12 buttons are used:

| Button | Action |
|---|---|
| D-pad Up / Down | Move selection in a list; adjust volume during playback |
| D-pad Left / Right | (unused in menus); skip backward/forward 60s during playback (5 min after 4 quick presses) |
| A | Confirm — enter a folder, play a file, select a menu option |
| B | Cancel — go back |
| Select + Start (together) | Exit the application (main menu only) |

## One-time Pi setup

Everything in this section is host configuration, not part of this repo — it needs to be redone if the SD card is ever reflashed.

### 1. System packages

```bash
sudo apt install -y bluez pipewire pipewire-pulse wireplumber libspa-0.2-bluetooth mpv
```

Do **not** install `bluez-alsa-utils` — it conflicts with the PipeWire Bluetooth path.

### 2. Enable user services on boot (headless)

```bash
loginctl enable-linger $USER
systemctl --user enable --now pipewire pipewire-pulse wireplumber
```

Without `enable-linger`, none of the user-level services below (PipeWire, WirePlumber, or Sleepcast itself) start on boot, since there's no active login session on a headless box to launch them.

### 3. WirePlumber Bluetooth fix

By default WirePlumber gates its Bluetooth monitor behind an active systemd-logind "seat", which a headless/SSH-only Pi never has — so no A2DP endpoints ever get registered with BlueZ. Create `~/.config/wireplumber/wireplumber.conf.d/99-disable-bluez-seat-monitoring.conf`:

```
wireplumber.profiles = {
  main = {
    monitor.bluez.seat-monitoring = disabled
  }
}
```

Restart WirePlumber (or reboot) after adding this. Verify with `bluetoothctl menu endpoint > list` — it should show populated A2DP endpoints.

### 4. Allow WiFi to be toggled without root

During playback, the app blocks the WiFi radio via `rfkill` — WiFi and Bluetooth share a single radio chip on this hardware, and active WiFi traffic causes audible stutter in the Bluetooth audio stream. It's unblocked again as soon as playback stops. Ethernet (wired or USB gadget) is unaffected either way.

The standalone `rfkill` command normally needs root, and the app runs as a regular user, so add a udev rule granting access:

```bash
echo 'KERNEL=="rfkill", MODE="0666"' | sudo tee /etc/udev/rules.d/71-rfkill.rules
sudo udevadm control --reload && sudo udevadm trigger
```

(Or reboot instead of the last line.)

### 5. Turn off the activity LED

The Pi's green ACT LED is bright enough to be visible at night. It's active-low on the Zero 2 W, so both lines below are required (the trigger override alone leaves it stuck *on*). Add to `/boot/firmware/config.txt` (Bookworm and later; `/boot/config.txt` on older Raspberry Pi OS releases):

```
dtparam=act_led_trigger=none
dtparam=act_led_activelow=on
```

Reboot for it to take effect.

### 6. Keep logs across reboots

Raspberry Pi OS keeps the systemd journal in RAM only (`/usr/lib/systemd/journald.conf.d/40-rpi-volatile-storage.conf`), so the app's logs are lost on every reboot or low-battery shutdown. Override it, capped so it can't fill the SD card:

```bash
sudo mkdir -p /etc/systemd/journald.conf.d /var/log/journal
printf '[Journal]\nStorage=persistent\nSystemMaxUse=50M\n' | sudo tee /etc/systemd/journald.conf.d/90-persistent-storage.conf
sudo systemctl restart systemd-journald
```

Logs from the previous boot: `journalctl --user -u sleepcast -b -1`.

### 7. Python environment

```bash
cd ~/sleepcast
python3 -m venv --system-site-packages .venv
.venv/bin/pip install -r requirements.txt
```

## Deploying

### App code

The app itself is deployed with plain git:

```bash
cd ~/sleepcast
git pull
```

### Music library

Audio files are **not** stored in git (they're large and make cloning/pulling painfully slow) — they're synced directly from your computer to the Pi with `scripts/sync_library.sh`, run from your machine:

```bash
scripts/sync_library.sh                # sync to the Pi over the fast USB-cable SSH connection (rpz-cable)
scripts/sync_library.sh rpz-wifi       # or over WiFi instead
scripts/sync_library.sh --dry-run      # preview what would transfer, without copying anything
scripts/sync_library.sh --delete       # also remove files on the Pi you've deleted/renamed locally
```

The library lives at `~/sleepcast/library` on the Pi, organized as folders of `.mp3`/`.m4a`/`.flac`/`.wav` files — any folder depth is supported, and the folder structure is exactly what you'll navigate on-device.

### Importing from YouTube

`scripts/import_playlist.py` fills `library/` from a YouTube playlist (public or unlisted). It downloads each video's audio as `.m4a`, and Claude sorts it into folders: one per creator, with subfolders per game or series once a creator has at least two of them (their other videos then go in `Misc/`), and a `01 - `, `02 - `, … release-order prefix for videos that form a series. It shows the plan and asks before changing anything. Re-running it on the same playlist only picks up videos added since the last run.

One-time setup on the desktop:

```bash
sudo dnf install ffmpeg-free
python3 -m venv .venv-importer
.venv-importer/bin/pip install -r scripts/importer-requirements.txt
```

The cataloging runs through Claude Code in headless mode (`claude -p`), so it uses your Claude subscription. No API key is needed. The script finds the `claude` command on your PATH, or the copy bundled with the VS Code extension; set `SLEEPCAST_CLAUDE=/path/to/claude` to point it elsewhere.

Usage:

```bash
scripts/import_playlist.py "https://www.youtube.com/playlist?list=..."   # preview, then [y]es / [e]dit / [N]o
scripts/import_playlist.py "<url>" --sync          # also sync to the Pi afterwards (rpz-cable, with --delete)
scripts/import_playlist.py --relayout              # re-apply names after hand-editing state/library_index.yaml
```

**Age-restricted videos** need a logged-in YouTube account. Export the account's cookies to `state/youtube_cookies.txt` (Netscape format): open a private window, log in to YouTube, export the youtube.com cookies with a "cookies.txt" browser extension, then close the private window without logging out. The login is only used to retry videos that fail with an age check. Without the file, those videos are skipped and picked up on a later run.

`[e]dit` opens the plan in `$EDITOR`, where you can change a video's creator, group, or title, or whether a group is numbered. Everything the importer knows is in `state/library_index.yaml`, and file names are always derived from it. To fix the catalog later, edit that file and run `--relayout`.

## Running it

Install the app as a user-level systemd service so it starts on boot and restarts if it crashes:

```bash
mkdir -p ~/.config/systemd/user
cp ~/sleepcast/sleepcast.service ~/.config/systemd/user/
systemctl --user daemon-reload
systemctl --user enable --now sleepcast.service
```

Check on it with:

```bash
systemctl --user status sleepcast.service
journalctl --user -u sleepcast.service -f   # live logs
```

After deploying new code or a fresh library sync, restart it with `systemctl --user restart sleepcast.service`.

## Using it

### Main menu

Two options: **Files** (opens the file browser) and **Bluetooth** (opens the Bluetooth menu). Press B at the main menu to exit the app.

### File browser

Navigate with Up/Down, enter a folder or play a file with A, go back with B (from the library root, B returns to the main menu).

Folders and other entries that lead to another menu — folders in the file browser, "Files"/"Bluetooth" on the main menu, "Pair New Device"/"Connect to Known Device" in the Bluetooth menu — are marked with a leading **`›`**. Files and other leaf entries (a playable track, a specific Bluetooth device) have no prefix. This is a front-loaded marker deliberately, not a trailing one, so you can tell what something is before a long name finishes scrolling into view.

If a selected item's name is too long to fit on screen, it scrolls automatically after a short pause; moving the selection resets it.

### Battery

Every menu shows a battery indicator in the top-right corner of the header (`[IIII]` with the percentage below it, one `I` per 25%), read from the Waveshare UPS HAT (C) over I2C (bus 1, address 0x43). This needs I2C enabled (`dtparam=i2c_arm=on` in `/boot/firmware/config.txt`) and the user in the `i2c` group; if the HAT can't be read, the indicator shows `--%` and nothing else changes.

When the battery drops to 4% (and isn't charging), the app shows "Battery low", stops playback, disconnects Bluetooth, exits, and powers the Pi off via `sudo -n systemctl poweroff` — so the user running the service needs passwordless sudo. The same check runs at startup, so turning the Pi on with a flat battery shuts it down again within ~15 seconds unless the charger is connected. The percentage curve and threshold live in `src/battery.py`.

### Bluetooth

From the Bluetooth menu:

- **Pair New Device** scans continuously for nearby discoverable devices and lists them as they're found. Selecting one pairs (or unpairs, if already paired) it, with a progress popup.
- **Connect to Known Device** lists devices already paired with the Pi. Selecting one connects (or disconnects, if already connected).

Pairing/trust persists across reboots. On startup, the app automatically tries to reconnect to the last-connected device, showing a brief toast with the result.

### Playback

Once a file is selected, the playback screen shows the title, elapsed/total time, and a progress bar.

- **A** — toggle play/pause
- **Left / Right** — skip backward/forward 60 seconds. Pressing either 4 times within 3 seconds switches to 5-minute steps, which last until neither has been pressed for 2 seconds
- **Up / Down** — volume, shown as a brief popup
- **B** — stop playback and go back to the file browser

## Project layout

```
src/            Application code (see docstrings in each file)
assets/         Fonts used by the UI
scripts/        Deployment helpers (sync_library.sh)
Sleep-cast.md   Living design doc: full feature spec, rationale, open items
sleepcast.service   systemd user unit (see "Running it" above)
```

For anything not covered here — the full feature spec, design rationale, or what's planned next — see [Sleep-cast.md](Sleep-cast.md).
