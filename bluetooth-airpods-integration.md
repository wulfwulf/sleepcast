# Bluetooth / AirPods Integration — Findings & Implementation Guide

**This document supersedes all previous Bluetooth findings docs for this project.** It reflects the full manual `bluetoothctl` investigation, including root causes discovered after the app's first implementation started hitting connection failures again. Treat everything below as current and verified against real hardware (Raspberry Pi Zero 2 W + Apple AirPods Pro) as of this write-up.

## 1. Architecture (confirmed)

The Pi acts as a Bluetooth A2DP **source** streaming audio to the AirPods, which act as the **sink** — the same relationship as pairing AirPods to a laptop, not the more commonly-tutorialized "Pi as a Bluetooth speaker" setup.

Audio stack: **PipeWire + WirePlumber** (not PulseAudio, not `bluez-alsa-utils`/BlueALSA). `mpv` plays through PipeWire's audio sink as normal; PipeWire's `bluez5` module (managed by WirePlumber) is what turns the AirPods into a selectable audio sink once connected.

Bluetooth stack: **BlueZ** (`bluetoothd`), driven over D-Bus. All pairing, trust, and connection state lives in BlueZ; PipeWire only cares about the audio transport once BlueZ has an active A2DP connection.

## 2. Required one-time system setup

```bash
sudo apt install -y bluez pipewire pipewire-pulse wireplumber libspa-0.2-bluetooth mpv
```

Do **not** install `bluez-alsa-utils` — it conflicts with the PipeWire Bluetooth path and was the source of earlier confusion.

```bash
loginctl enable-linger <user>
systemctl --user enable --now pipewire pipewire-pulse wireplumber
```

`enable-linger` is required on a headless box — without it, the user-level PipeWire/WirePlumber services never start because there's no active login session to launch them.

### The critical WirePlumber fix

By default, WirePlumber's `main` profile gates its Bluetooth (`bluez5`) monitor behind systemd-logind "seat" activity (`monitor.bluez.seat-monitoring`). An SSH-only headless session never has an active seat, so the monitor silently never loads and **zero A2DP endpoints get registered with `bluetoothd`** — with no error logged anywhere. This produces `br-connection-profile-unavailable` (see §3.1).

Fix — create `~/.config/wireplumber/wireplumber.conf.d/99-disable-bluez-seat-monitoring.conf`:

```
wireplumber.profiles = {
  main = {
    monitor.bluez.seat-monitoring = disabled
  }
}
```

Restart WirePlumber (or reboot) after adding this. Verify it worked with `bluetoothctl menu endpoint > list` — it should show populated A2DP endpoints, not an empty list.

This config survives reboots. It only needs to be set once per Pi (or once per user account if a different service user is introduced later).

## 3. The three confirmed failure modes

Manual testing surfaced three genuinely distinct failure modes, at three different layers of the stack. They were easy to conflate during live debugging because they produce superficially similar symptoms (a connection that starts and then fails), but they have different causes and need different handling.

### 3.1 `br-connection-profile-unavailable` — no A2DP endpoints registered

**Cause:** WirePlumber's seat-monitoring gate (§2) prevented the Bluetooth monitor from ever loading, so `bluetoothd` has no A2DP sink/source endpoints to offer. This is a one-time environment misconfiguration, not something the app needs to handle at runtime.

**Fix:** the WirePlumber config override above. Confirmed permanent — survives reboots once applied.

### 3.2 `br-connection-canceled` / `br-connection-refused` / `br-connection-unknown` — authorization stalls

**Symptom:** connect attempts fail with one of these three error strings, often flapping rapidly (`Connected: yes` → `Connected: no` cycling on its own, sometimes without an explicit `connect` command in between, as the AirPods retry automatically).

**Root cause:** BlueZ requires a registered Bluetooth agent to authorize each profile/service a device connects to (`AuthorizeService`, `RequestConfirmation`, etc. on `org.bluez.Agent1`). A device with `Trusted: yes` gets this authorized automatically by `bluetoothd`; an untrusted device requires the agent to answer interactively. In `bluetoothctl` this shows up as a visible `Authorize service (yes/no):` prompt.

Critically, **`bluetoothctl remove` clears the `Trusted` flag along with the bond.** Every time the AirPods were removed and re-paired during testing without re-running `trust`, subsequent connects needed interactive authorization again — and if nothing answers that request promptly (which is exactly what will happen in an unattended app with no interactive agent), the connection attempt stalls and eventually reports `canceled`/`refused`/`unknown`. This fully explains the flapping failure streaks seen throughout testing: they cluster immediately after a `remove`, and stop once `trust` is re-applied or the prompts are manually answered.

A secondary, rarer contributor at this same symptom layer is a known open BlueZ bug ([bluez#2427](https://github.com/bluez/bluez/issues/2427)) — a timing-dependent race in `bluetoothd`'s Cross-Transport Key Derivation (CTKD) for dual-mode (BR/EDR+LE) devices like AirPods, where the daemon's own second internal authentication attempt can collide with its own state tracking. This is timing/luck-dependent and not fully within the app's control; a full AirPods factory reset (hold the case button ~15s until amber-then-white) plus a clean re-pair is a documented but non-guaranteed workaround if it's ever hit in isolation.

**Implication for the app (this is the important one):** the app cannot rely on `Trusted` staying set, and it cannot rely on a human being present to answer authorization prompts. It must:
- Re-run `trust` (or set the `Trusted` property directly) immediately after every successful pair, and treat any `remove` as something that requires re-trusting before the next connect.
- Register its own Bluetooth agent that implements `AuthorizeService` and the other callback methods, answering "yes" automatically for the known device rather than depending on `bluetoothctl`'s interactive default agent (which has no equivalent when driving BlueZ directly over D-Bus, and can't be safely scripted around from outside).

### 3.3 `br-connection-page-timeout` — AirPods physically unreachable (case closed)

**Symptom:** connect attempts fail cleanly with `br-connection-page-timeout`, with no authorization prompts and no flapping — just a single clean failure per attempt.

**Root cause:** this is fundamentally different from the other two. `br-connection-page-timeout` maps to HCI error 0x04 ("Page Timeout"), generated at the Bluetooth baseband layer — it means the Pi's controller paged the AirPods' known address and got no response at all, *before* any bonding, trust, or profile negotiation even begins. Isolated testing (holding `Trusted: yes` constant and varying only case-open/case-closed) confirmed this occurs specifically and repeatably when the AirPods are in their case with the lid closed. This matches Apple's case behavior: with the lid shut, the earbuds' classic BT radio stops responding to page requests (whatever BLE activity may continue for Find My separation alerts is a different radio mode and doesn't help here).

**This is not a bug and not fixable at the software/BlueZ/PipeWire layer.** If the case is closed, the AirPods are not listening, full stop — no amount of D-Bus/agent/trust configuration changes that. The correct handling is behavioral, not corrective.

**Implication for the app:** treat `br-connection-page-timeout` as a distinct, expected condition rather than an error to recover from. On seeing it, back off and retry periodically (the AirPods may be taken out of the case at any time) rather than escalating, resetting trust, or re-pairing — none of which will help while the case is closed, and re-pairing in particular is actively harmful here since it clears `Trusted` and sets up failure mode 3.2 for the next attempt.

## 4. Confirmed manual command flow (reference)

For manual verification / debugging, this sequence reliably re-establishes a clean connection:

```
bluetoothctl
power on
agent on
default-agent
scan on
# wait for the AirPods to appear, then:
scan off
pair CC:C9:5D:5C:7B:CA
trust CC:C9:5D:5C:7B:CA
connect CC:C9:5D:5C:7B:CA a2dp-sink
```

Notes:
- Using the profile-specific form (`connect <MAC> a2dp-sink`) avoids a separate known BlueZ issue where simultaneous multi-profile connection attempts (e.g. Handsfree + A2DP) can collide and both get refused.
- `trust` must be re-run after any `remove` — see §3.2.
- Pairing/trust data persists across Pi reboots (`/var/lib/bluetooth/`); only the live connection needs to be re-established each session, since AirPods don't proactively reconnect to a non-Apple host on their own — though once trust and authorization are properly settled, they *will* auto-reconnect on their own when taken out of the case/put in ears, without an explicit `connect` call, mirroring normal AirPods behavior on an iPhone.
- AirPods bonding is per-host and independent of the iPhone's own bond — no iPhone-side changes are needed.

## 5. Recommended Python Bluetooth library: `dbus-fast`

Revisiting the library choice against the findings above — specifically the requirement in §3.2 to run a real Bluetooth agent and answer authorization requests programmatically — makes the decision more clear-cut than it was before any hardware testing happened. The app's Bluetooth layer needs to do three things that materially constrain the choice:

1. **Implement and register a custom `org.bluez.Agent1` object** so `AuthorizeService`/`RequestConfirmation`/etc. get answered automatically instead of stalling. This requires a library that can *host* a D-Bus service (export callable methods that BlueZ calls into), not just call BlueZ's methods.
2. **React to state changes as they happen** — `Connected`, `ServicesResolved`, `Trusted`, and transport creation/removal are all delivered as D-Bus `PropertiesChanged` signals, and the app needs to catch the AirPods' own spontaneous reconnects (§4) as well as connection drops, not just poll after issuing a command.
3. **Distinguish error conditions by their exact D-Bus error message** — `br-connection-page-timeout` needs different handling (passive retry) than `br-connection-canceled`/`refused`/`unknown` (re-check trust/agent state) — which requires a library that surfaces the raw error name/message from a failed method call rather than collapsing everything to a generic failure.

`dbus-fast` satisfies all three cleanly: it's asyncio-native, its `ServiceInterface` class with `@dbus_method`/`@dbus_property`/`@dbus_signal` decorators is exactly what's needed to implement the Agent1 interface and register it via `AgentManager1.RegisterAgent`, and its async client (`aio.ProxyInterface`) supports subscribing to `PropertiesChanged` signals directly. It's actively maintained (currently v5.0.22, part of the `Bluetooth-Devices` GitHub org that also maintains `bleak`), pure-Python with no C extension build step (relevant on a Pi Zero 2 W), and failed method calls raise exceptions carrying the original D-Bus error name and message intact, so `br-connection-page-timeout` vs. `br-connection-canceled` can be matched directly in a `try`/`except`.

| Library | Verdict | Why |
|---|---|---|
| **dbus-fast** | **Recommended** | Asyncio-native; can both call BlueZ and host the Agent1 service BlueZ calls back into; async `PropertiesChanged` subscriptions; preserves exact D-Bus error names for retry logic; actively maintained, pure Python. |
| `subprocess` + `bluetoothctl` | Not recommended (revised down from earlier "MVP fallback") | Cannot host a custom agent — `bluetoothctl` registers its own interactive agent, and driving its "Authorize service (yes/no)" prompts from outside via a pty/pexpect wrapper is exactly the kind of fragile, timing-sensitive scripting that produced the authorization stalls documented in §3.2 during manual testing. Usable only for the simplest one-shot commands, not for reliable unattended operation. |
| `bleak` | Ruled out | BLE (GATT) only — cannot do classic BR/EDR A2DP at all. |
| `bluezero` | Ruled out | Built around BLE/GATT peripheral-central patterns, not classic A2DP source/sink workflows or agent registration. |
| `dbus-python` / `pydbus` | Not recommended | Can technically implement an Agent1 service, but both are synchronous and built around the GLib main loop, which would need to co-exist with (or take over) the app's main loop alongside `mpv` playback — more friction than `dbus-fast`'s asyncio model for no real benefit. Both are also less actively maintained than `dbus-fast`. |

## 6. Suggested implementation shape

At a high level, the Bluetooth layer needs:

- **An `Agent1` service class** (via `dbus-fast`'s `ServiceInterface`), registered once at startup through `AgentManager1.RegisterAgent(path, "NoInputNoOutput")` (or `"DisplayYesNo"` if any confirmation UI is ever wanted), that auto-approves `AuthorizeService` and any pairing confirmation for the known AirPods MAC — this is what replaces the interactive `bluetoothctl` prompts.
- **A connection manager** that: calls `trust` (sets the `Trusted` property) immediately after every successful pair or re-pair; issues `Connect` (optionally profile-scoped to A2DP) on request; and subscribes to `PropertiesChanged` on the `Device1` object to detect connects, disconnects, and the AirPods' own spontaneous reconnects without polling.
- **Differentiated retry logic keyed on the D-Bus error message**, not just "connect failed":
  - `br-connection-page-timeout` → passive backoff-and-retry (device physically unreachable, e.g. case closed); do not re-pair or reset trust.
  - `br-connection-canceled` / `refused` / `unknown` → check/re-apply `Trusted`, confirm the agent is still registered, then retry; if these persist across several attempts, this is the rare CTKD-race case where a full remove + re-pair (and, if needed, an AirPods factory reset) may be the only recourse.
  - `br-connection-profile-unavailable` → this indicates the environment-level WirePlumber fix (§2) isn't in place or didn't survive; this shouldn't occur at runtime once the system config is correct, so treat it as a startup/environment check rather than a retry case.

## 7. Open items / not yet tested

- Whether case-*open*-but-lid-not-fully-closed, or out-of-case-but-not-in-ears, produces the same page-timeout behavior as fully closed — only the two extremes (closed case vs. in-ears) have been isolated so far.
- The Agent1/auto-authorize approach has been validated conceptually against BlueZ's documented behavior and confirmed against the manual `Authorize service` prompts seen in testing, but not yet exercised end-to-end through the actual app.
- Whether the CTKD race (§3.2) recurs under sustained app usage over days/weeks, versus being effectively a non-issue once `Trusted` is consistently maintained.
- Adapter auto-power-on-boot behavior hasn't been re-verified since the WirePlumber fix was applied.
