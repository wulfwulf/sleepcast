# Sleepcast

A bedside MP3 player built on a Raspberry Pi Zero 2 W and a GamePi13 handheld HAT. Browse folders of audio files and play them back over Bluetooth headphones, controlled entirely with the HAT's D-pad and buttons.

## Hardware

- **Raspberry Pi Zero 2 W**
- **GamePi13** — a Waveshare LCD game HAT: 1.3" IPS screen, 240x240 resolution, ST7789 driver chip over SPI, 12 buttons, 3.5mm audio jack + onboard speaker

Only 6 of the HAT's 12 buttons are used:

| Button | Action |
|---|---|
| D-pad Up / Down | Move selection in a list; adjust volume during playback |
| D-pad Left / Right | (unused in menus); skip backward/forward 15s during playback |
| A | Confirm — enter a folder, play a file, select a menu option |
| B | Cancel — go back / exit |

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

See [bluetooth-airpods-integration.md](bluetooth-airpods-integration.md) for the full hardware-verified writeup of this and other Bluetooth failure modes.

### 4. Allow WiFi to be toggled without root

During playback, the app blocks the WiFi radio via `rfkill` — WiFi and Bluetooth share a single radio chip on this hardware, and active WiFi traffic causes audible stutter in the Bluetooth audio stream. It's unblocked again as soon as playback stops. Ethernet (wired or USB gadget) is unaffected either way.

> **Currently disabled** for battery testing (`BLOCK_WIFI_DURING_PLAYBACK` in `src/main.py`), so the Pi can be monitored over WiFi.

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

### 6. Python environment

```bash
cd ~/sleepcast
python3 -m venv .venv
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

## Logs and troubleshooting

The app writes timestamped logs to `~/sleepcast/logs/`:

- `sleepcast.log` (rotated at 5 MB, 5 old files kept): everything the app logs, plus:
  - a `health:` line every 30 s (app state, Bluetooth connection, Pi under-voltage/throttle flags, CPU temp, load, memory, WiFi state)
  - every BlueZ signal for the connected device (connects/drops, disconnect reason where BlueZ reports one, A2DP transport state)
  - mpv's own warnings and errors
  - a stack dump of every thread if the main loop stops responding for 5 s
- `crash.log`: native crash dumps (e.g. a segfault inside libmpv)

```bash
tail -f ~/sleepcast/logs/sleepcast.log
```

To hand a test run over for troubleshooting, run `scripts/collect_logs.sh` on the Pi. It bundles the app logs, the relevant system journals (bluetoothd, PipeWire/WirePlumber, kernel) and any battery logger CSVs into one `~/sleepcast-debug-<timestamp>.tar.gz`. For logs from before a reboot (e.g. after the battery ran flat) to survive, the system journal must be persistent: `sudo mkdir -p /var/log/journal && sudo systemctl restart systemd-journald`.

## Using it

### Main menu

Two options: **Files** (opens the file browser) and **Bluetooth** (opens the Bluetooth menu). Press B at the main menu to exit the app.

### File browser

Navigate with Up/Down, enter a folder or play a file with A, go back with B (from the library root, B returns to the main menu).

Folders and other entries that lead to another menu — folders in the file browser, "Files"/"Bluetooth" on the main menu, "Pair New Device"/"Connect to Known Device" in the Bluetooth menu — are marked with a leading **`›`**. Files and other leaf entries (a playable track, a specific Bluetooth device) have no prefix. This is a front-loaded marker deliberately, not a trailing one, so you can tell what something is before a long name finishes scrolling into view.

If a selected item's name is too long to fit on screen, it scrolls automatically after a short pause; moving the selection resets it.

### Bluetooth

From the Bluetooth menu:

- **Pair New Device** scans continuously for nearby discoverable devices (a spinner in the header shows the scan is active) and lists them as they're found. Selecting one pairs (or unpairs, if already paired) it, with a progress popup.
- **Connect to Known Device** lists devices already paired with the Pi. Selecting one connects (or disconnects, if already connected).

Pairing/trust persists across reboots. On startup, the app automatically tries to reconnect to the last-connected device, showing a brief toast with the result.

### Playback

Once a file is selected, the playback screen shows the title, elapsed/total time, and a progress bar.

- **A** — toggle play/pause
- **Left / Right** — skip backward/forward 15 seconds
- **Up / Down** — volume, shown as a brief popup
- **B** — back to the file browser (playback continues)

## Project layout

```
src/            Application code (see docstrings in each file)
assets/         Fonts used by the UI
scripts/        Deployment/debug helpers (sync_library.sh, collect_logs.sh)
Sleep-cast.md   Living design doc: full feature spec, rationale, open items
bluetooth-airpods-integration.md   Hardware-verified BlueZ/PipeWire/AirPods findings
sleepcast.service   systemd user unit (see "Running it" above)
```

For anything not covered here — the full feature spec, design rationale, or what's planned next — see [Sleep-cast.md](Sleep-cast.md).
