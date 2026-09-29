"""
Bluetooth manager: BlueZ D-Bus integration over dbus-fast.

BlueZ is driven entirely over D-Bus (see bluetooth-airpods-integration.md).
dbus-fast is asyncio-native, so this module runs its own event loop on a
background thread and exposes a thread-safe, non-blocking API that the
app's synchronous main loop can poll each tick without ever awaiting
anything itself.

Findings this module implements (see bluetooth-airpods-integration.md for
the full hardware-verified writeup):
- A custom org.bluez.Agent1 is registered and auto-approves every
  authorization/confirmation callback, since there's no UI for a human to
  answer an interactive prompt and an unanswered one stalls the connection
  (3.2).
- Trusted is reasserted immediately before every connect attempt, not just
  once after pairing, since it can't be relied on to have stayed set (3.2).
- Connect errors are classified by their D-Bus error text so
  br-connection-page-timeout (device physically unreachable, e.g. AirPods
  case closed) is handled differently from an auth stall like
  br-connection-canceled/refused/unknown (3.1-3.3).
- Profile-scoped connect (A2DP sink UUID) is used instead of the
  multi-profile Connect(), matching the confirmed-working `bluetoothctl
  connect <mac> a2dp-sink` flow (4).
"""

import asyncio
import json
import logging
import threading
from concurrent.futures import Future
from dataclasses import dataclass
from pathlib import Path

from dbus_fast import BusType, Message, MessageType, Variant, unpack_variants
from dbus_fast.aio import MessageBus
from dbus_fast.errors import DBusError, InterfaceNotFoundError
from dbus_fast.service import ServiceInterface, method

BLUEZ_SERVICE = "org.bluez"
ADAPTER_PATH = "/org/bluez/hci0"
AGENT_PATH = "/org/sleepcast/agent"

log = logging.getLogger("bluetooth")

# A2DP Sink service class UUID. The AirPods are the sink and the Pi is the
# source, so this is the profile the Pi connects *to* on the AirPods' side.
A2DP_SINK_UUID = "0000110b-0000-1000-8000-00805f9b34fb"

CONNECT_TIMEOUT = 10.0  # seconds - matches the Sleep-cast.md Bluetooth spec
SHORT_OP_TIMEOUT = 5.0  # seconds - disconnect/unpair are local/fast, no need for the full connect budget

# Backoff before the single automatic retry on pair/connect. Hardware testing
# showed transient failures (BlueZ CTKD auth races during pairing, and a
# stale-socket "br-connection-create-socket" right after a disconnect) that
# succeed on a same-session retry a moment later with no other change.
PAIR_RETRY_DELAY = 1.5   # seconds
CONNECT_RETRY_DELAY = 1.5  # seconds

# Properties that change constantly while a device is in range/advertising
# and would drown out the signal log without saying anything about why a
# connection dropped.
_NOISY_PROPERTIES = {"RSSI", "TxPower", "ManufacturerData", "ServiceData", "AdvertisingFlags", "AdvertisingData"}

_ERROR_MESSAGES = {
    "page_timeout": "Not in range",
    "auth_stall": "Connection failed",
    "profile_unavailable": "Bluetooth unavailable",
    "not_found": "Not paired",
    "unknown": "Connection failed",
}


@dataclass
class DeviceInfo:
    """A Bluetooth device as shown in a device-list menu."""
    mac: str
    name: str
    paired: bool = False
    connected: bool = False


@dataclass
class OperationResult:
    """Outcome of a pair/connect request, as polled from the main loop."""
    success: bool
    message: str
    error_kind: str = None  # "page_timeout" | "auth_stall" | "profile_unavailable" | "unknown" | None


@dataclass
class ConnectionState:
    mac: str = None
    name: str = None
    connected: bool = False


def _mac_to_path(mac):
    return f"{ADAPTER_PATH}/dev_{mac.replace(':', '_').upper()}"


def _classify_error(exc):
    """Map a D-Bus error's text to one of the failure modes in
    bluetooth-airpods-integration.md section 3, so the caller can decide
    whether to retry, back off, or surface an environment problem."""
    text = str(exc).lower()
    if "page-timeout" in text or "page timeout" in text:
        return "page_timeout"
    if "profile-unavailable" in text:
        return "profile_unavailable"
    if "canceled" in text or "cancelled" in text or "refused" in text or "connection-unknown" in text:
        return "auth_stall"
    return "unknown"


class _Agent(ServiceInterface):
    """org.bluez.Agent1 that auto-approves everything.

    This is a single-purpose unattended device with one known peer
    (AirPods) and no UI for answering an interactive prompt, so every
    callback approves by returning normally (BlueZ treats a raised
    org.bluez.Error.Rejected/.Canceled as a refusal and a normal return as
    approval - there is no "yes" to send otherwise).
    """

    def __init__(self):
        super().__init__("org.bluez.Agent1")

    @method()
    def Release(self):
        pass

    @method()
    def RequestPinCode(self, device: "o") -> "s":
        return "0000"

    @method()
    def DisplayPinCode(self, device: "o", pincode: "s"):
        pass

    @method()
    def RequestPasskey(self, device: "o") -> "u":
        return 0

    @method()
    def DisplayPasskey(self, device: "o", passkey: "u", entered: "q"):
        pass

    @method()
    def RequestConfirmation(self, device: "o", passkey: "u"):
        pass

    @method()
    def RequestAuthorization(self, device: "o"):
        pass

    @method()
    def AuthorizeService(self, device: "o", uuid: "s"):
        pass

    @method()
    def Cancel(self):
        pass


class BluetoothManager:
    """Thread-safe façade over BlueZ, driven from a background asyncio loop.

    Every public method is safe to call from the synchronous main loop and
    returns immediately. Pair/connect requests return a
    concurrent.futures.Future[OperationResult] to be polled with
    `.done()`/`.result()` rather than awaited or blocked on.
    """

    def __init__(self, state_file):
        self.state_file = Path(state_file)

        self._loop = None
        self._thread = None
        self._bus = None
        self._agent = None
        self._ready = threading.Event()

        self._discovering = False
        self._discover_task = None
        self._devices_lock = threading.Lock()
        self._discovered = {}  # mac -> DeviceInfo

        self._connection_lock = threading.Lock()
        self._connection_state = ConnectionState()
        self._watched_macs = set()
        self._watch_handles = {}  # mac -> (Properties proxy interface, callback)
        self._disconnect_requested = set()  # macs we're disconnecting on purpose, so the drop isn't logged as unexpected

    # -- lifecycle --------------------------------------------------

    def start(self):
        """Start the background event loop and block (briefly) until the
        agent is registered and the adapter is powered on."""
        self._thread = threading.Thread(target=self._run_loop, daemon=True)
        self._thread.start()
        self._ready.wait(timeout=10.0)

    def stop(self):
        if self._loop is None:
            return
        asyncio.run_coroutine_threadsafe(self._shutdown(), self._loop)
        if self._thread:
            self._thread.join(timeout=5.0)

    def _run_loop(self):
        self._loop = asyncio.new_event_loop()
        asyncio.set_event_loop(self._loop)
        self._loop.create_task(self._setup())
        self._loop.run_forever()

    async def _setup(self):
        try:
            self._bus = await MessageBus(bus_type=BusType.SYSTEM).connect()
            self._agent = _Agent()
            self._bus.export(AGENT_PATH, self._agent)

            agent_manager = await self._proxy("/org/bluez", "org.bluez.AgentManager1")
            await agent_manager.call_register_agent(AGENT_PATH, "NoInputNoOutput")
            await agent_manager.call_request_default_agent(AGENT_PATH)

            props = await self._props(ADAPTER_PATH)
            await props.call_set("org.bluez.Adapter1", "Powered", Variant("b", True))
            log.info("agent registered, adapter powered on")

            await self._install_signal_logger()
        except Exception as e:
            log.error(f"setup failed: {e!r}")
        finally:
            self._ready.set()

    async def _shutdown(self):
        try:
            await self._stop_discovery_async()
        except Exception:
            pass
        if self._bus:
            self._bus.disconnect()
        self._loop.stop()

    # -- diagnostics ------------------------------------------------------

    async def _install_signal_logger(self):
        """Log every BlueZ signal about the adapter and the connected
        device(s), for troubleshooting unexpected disconnects.

        This catches more than the Connected watch in _watch_device: the
        MediaTransport1 (the actual A2DP audio stream) appearing, changing
        State and disappearing, and on newer BlueZ versions the Device1
        `Disconnected` signal, whose reason (e.g. org.bluez.Reason.Timeout
        vs .Remote vs .Local) says whether the link was lost over the air or
        the AirPods chose to drop it.
        """
        rules = [
            f"type='signal',sender='{BLUEZ_SERVICE}',path_namespace='{ADAPTER_PATH}'",
            f"type='signal',sender='{BLUEZ_SERVICE}',interface='org.freedesktop.DBus.ObjectManager'",
        ]
        for rule in rules:
            await self._bus.call(Message(
                destination="org.freedesktop.DBus",
                path="/org/freedesktop/DBus",
                interface="org.freedesktop.DBus",
                member="AddMatch",
                signature="s",
                body=[rule],
            ))
        self._bus.add_message_handler(self._log_bluez_signal)

    def _log_bluez_signal(self, msg):
        # Runs on the event loop thread for every incoming message; must
        # return None so the message still reaches its normal handlers.
        if msg.message_type != MessageType.SIGNAL:
            return None
        if msg.interface == "org.freedesktop.DBus.ObjectManager":
            target = msg.body[0] if msg.body else ""
        else:
            target = msg.path or ""
        # Only the adapter itself and devices we've connected to this run -
        # every nearby device during discovery would flood the log otherwise.
        watched = [_mac_to_path(mac) for mac in self._watched_macs]
        if target != ADAPTER_PATH and not any(target.startswith(p) for p in watched):
            return None

        if msg.member == "PropertiesChanged":
            interface, changed, invalidated = msg.body
            changed = {k: v for k, v in unpack_variants(changed).items() if k not in _NOISY_PROPERTIES}
            if not changed and not invalidated:
                return None
            detail = f"{interface} {changed}" + (f" invalidated={invalidated}" if invalidated else "")
        elif msg.member == "InterfacesAdded":
            detail = str(list(msg.body[1].keys()))
        else:
            detail = str(unpack_variants(msg.body))
        short_path = target.removeprefix(ADAPTER_PATH) or "adapter"
        log.info(f"signal {short_path} {msg.member} {detail}")
        return None

    # -- D-Bus helpers ------------------------------------------------

    async def _proxy(self, path, iface_name):
        introspection = await self._bus.introspect(BLUEZ_SERVICE, path)
        obj = self._bus.get_proxy_object(BLUEZ_SERVICE, path, introspection)
        return obj.get_interface(iface_name)

    async def _props(self, path):
        return await self._proxy(path, "org.freedesktop.DBus.Properties")

    # -- discovery (Pair New Device) -----------------------------------

    def start_discovery(self):
        if self._loop is None:
            return
        asyncio.run_coroutine_threadsafe(self._start_discovery_async(), self._loop)

    def stop_discovery(self):
        if self._loop is None:
            return
        asyncio.run_coroutine_threadsafe(self._stop_discovery_async(), self._loop)

    def is_discovering(self):
        return self._discovering

    def get_discovered_devices(self):
        """Snapshot of currently-visible, named devices, sorted by name.
        Unnamed devices (anonymous BLE advertisers) are filtered out."""
        with self._devices_lock:
            return sorted(self._discovered.values(), key=lambda d: d.name.lower())

    async def _start_discovery_async(self):
        if self._discovering:
            return
        try:
            adapter = await self._proxy(ADAPTER_PATH, "org.bluez.Adapter1")
            await adapter.call_start_discovery()
            self._discovering = True
            with self._devices_lock:
                self._discovered = {}
            self._discover_task = self._loop.create_task(self._poll_discovered())
            log.info("Adapter1.StartDiscovery()")
        except DBusError as e:
            log.warning(f"start_discovery failed: {e.type}: {e.text}")

    async def _stop_discovery_async(self):
        if not self._discovering:
            return
        self._discovering = False
        if self._discover_task:
            self._discover_task.cancel()
            self._discover_task = None
        try:
            adapter = await self._proxy(ADAPTER_PATH, "org.bluez.Adapter1")
            await adapter.call_stop_discovery()
            log.info("Adapter1.StopDiscovery()")
        except DBusError as e:
            log.warning(f"stop_discovery failed (adapter may already be idle): {e.type}: {e.text}")
        with self._devices_lock:
            self._discovered = {}

    async def _poll_discovered(self):
        # GetManagedObjects() polled on an interval is simpler and plenty
        # responsive for a "nearby devices" list than wiring up
        # InterfacesAdded/PropertiesChanged signals for every candidate
        # device - unlike the operational Connected-state tracking in
        # _watch_device, nothing here needs sub-second reactivity.
        try:
            om = await self._proxy("/", "org.freedesktop.DBus.ObjectManager")
            while self._discovering:
                objects = await om.call_get_managed_objects()
                found = {}
                for path, ifaces in objects.items():
                    if not path.startswith(ADAPTER_PATH + "/"):
                        continue
                    dev = ifaces.get("org.bluez.Device1")
                    if not dev:
                        continue
                    name = dev.get("Name")
                    address = dev.get("Address")
                    if name is None or address is None:
                        continue
                    paired = dev.get("Paired")
                    found[address.value] = DeviceInfo(
                        mac=address.value,
                        name=name.value,
                        paired=bool(paired and paired.value),
                    )
                with self._devices_lock:
                    self._discovered = found
                await asyncio.sleep(1.0)
        except asyncio.CancelledError:
            pass
        except Exception as e:
            log.warning(f"discovery poll failed: {e!r}")

    # -- known/paired devices (Connect to Known Device) ------------------

    def get_known_devices(self):
        """Paired devices, sorted by name. This is a single fast local
        D-Bus call (no network round-trip), so it's fine to block the
        caller briefly rather than route it through the Future/poll
        pattern used for pair/connect."""
        if self._loop is None:
            return []
        future = asyncio.run_coroutine_threadsafe(self._get_known_devices_async(), self._loop)
        try:
            return future.result(timeout=5.0)
        except Exception as e:
            log.warning(f"get_known_devices failed: {e!r}")
            return []

    async def _get_known_devices_async(self):
        om = await self._proxy("/", "org.freedesktop.DBus.ObjectManager")
        objects = await om.call_get_managed_objects()
        result = []
        for path, ifaces in objects.items():
            if not path.startswith(ADAPTER_PATH + "/"):
                continue
            dev = ifaces.get("org.bluez.Device1")
            if not dev:
                continue
            paired = dev.get("Paired")
            if not paired or not paired.value:
                continue
            name = dev.get("Name")
            address = dev.get("Address")
            if name is None or address is None:
                continue
            connected = dev.get("Connected")
            result.append(DeviceInfo(
                mac=address.value,
                name=name.value,
                paired=True,
                connected=bool(connected and connected.value),
            ))
        result.sort(key=lambda d: d.name.lower())
        return result

    # -- pair / connect -------------------------------------------------

    def request_pair(self, mac):
        """Pair with and trust `mac`. Returns a Future[OperationResult]."""
        result = Future()
        if self._loop is None:
            result.set_result(OperationResult(False, "Bluetooth unavailable", "profile_unavailable"))
            return result
        asyncio.run_coroutine_threadsafe(self._pair_async(mac, result), self._loop)
        return result

    async def _pair_async(self, mac, result, _retried=False):
        # An active inquiry scan competing for the radio while we try to
        # page the device for pairing is a well-known BlueZ failure mode -
        # it's why the manual bluetoothctl flow always does `scan off`
        # right before `pair`. Mirror that here: pause discovery for the
        # duration of the Pair() call and resume it afterwards so "Pair New
        # Device" still scans continuously the rest of the time.
        was_discovering = self._discovering
        if was_discovering:
            log.info(f"pausing discovery to pair {mac}")
            await self._stop_discovery_async()

        outcome = None  # OperationResult once decided; staying None means "retry"
        try:
            path = _mac_to_path(mac)
            device = await self._proxy(path, "org.bluez.Device1")
            props = await self._props(path)

            already_paired = False
            try:
                paired = await props.call_get("org.bluez.Device1", "Paired")
                already_paired = bool(paired.value)
            except DBusError:
                pass

            if already_paired:
                log.info(f"{mac} already paired, skipping Pair()")
            else:
                log.info(f"Device1.Pair() {mac}")
                await asyncio.wait_for(device.call_pair(), timeout=CONNECT_TIMEOUT)

            # Must be re-applied every time, including right after pairing -
            # see the module docstring / integration doc 3.2.
            await props.call_set("org.bluez.Device1", "Trusted", Variant("b", True))
            log.info(f"paired and trusted {mac}")
            outcome = OperationResult(True, "Paired")
        except asyncio.TimeoutError:
            # Abandoning our local await isn't enough - BlueZ's own pairing
            # procedure is still running unless explicitly told to stop, and
            # a dangling one rejects every subsequent Pair() with an instant
            # "InProgress" error until it eventually clears itself out. This
            # is the same InProgress cascade seen during earlier debugging
            # of this feature (see project memory).
            log.warning(f"Pair() timed out on {mac}, cancelling")
            try:
                device = await self._proxy(_mac_to_path(mac), "org.bluez.Device1")
                await device.call_cancel_pairing()
            except DBusError as cancel_err:
                log.warning(f"CancelPairing() failed: {cancel_err.type}: {cancel_err.text}")
            if _retried:
                outcome = OperationResult(False, "Not in range", "page_timeout")
        except DBusError as e:
            kind = _classify_error(e)
            log.warning(f"pair failed on {mac}: {e.type}: {e.text} (classified as {kind})")
            # Everything except a genuinely unreachable device or a broken
            # environment gets one retry - hardware testing showed
            # AuthenticationTimeout/AuthenticationCanceled during Pair() are
            # a real, observed-in-practice BlueZ CTKD race for dual-mode
            # AirPods (integration doc 3.2's bluez#2427 note): attempt 1
            # fails or hangs, attempt 2 succeeds, with no other change.
            if kind in ("page_timeout", "profile_unavailable") or _retried:
                outcome = OperationResult(False, _ERROR_MESSAGES[kind], kind)
        except Exception as e:
            log.warning(f"pair failed: {e!r}")
            outcome = OperationResult(False, "Failed", "unknown")
        finally:
            if was_discovering:
                log.info(f"resuming discovery after pairing {mac}")
                await self._start_discovery_async()

        if outcome is not None:
            result.set_result(outcome)
        else:
            log.info(f"retrying pair with {mac} after {PAIR_RETRY_DELAY}s")
            await asyncio.sleep(PAIR_RETRY_DELAY)
            await self._pair_async(mac, result, _retried=True)

    def request_connect(self, mac, timeout=CONNECT_TIMEOUT):
        """Connect the A2DP profile to `mac`. Returns a Future[OperationResult]."""
        result = Future()
        if self._loop is None:
            result.set_result(OperationResult(False, "Bluetooth unavailable", "profile_unavailable"))
            return result
        asyncio.run_coroutine_threadsafe(self._connect_async(mac, timeout, result), self._loop)
        return result

    def request_connect_last_known(self, timeout=CONNECT_TIMEOUT):
        """Auto-reconnect to the last device we successfully connected to,
        if any. Returns None (nothing to do) or a Future[OperationResult]."""
        mac = self._load_last_connected()
        if not mac:
            return None
        return self.request_connect(mac, timeout=timeout)

    async def _connect_async(self, mac, timeout, result, _retried=False):
        try:
            path = _mac_to_path(mac)
            device = await self._proxy(path, "org.bluez.Device1")
            props = await self._props(path)

            # Reasserted before every connect, not just after pairing -
            # Trusted can't be relied on to have stayed set (3.2).
            await props.call_set("org.bluez.Device1", "Trusted", Variant("b", True))

            # Profile-scoped connect avoids a known BlueZ issue where
            # simultaneous multi-profile connects can collide and both get
            # refused (integration doc, section 4).
            log.info(f"Device1.ConnectProfile(a2dp-sink) {mac}")
            await asyncio.wait_for(device.call_connect_profile(A2DP_SINK_UUID), timeout=timeout)

            name = await props.call_get("org.bluez.Device1", "Name")
            self._set_connection_state(mac, name.value, True)
            self._disconnect_requested.discard(mac)  # in case an earlier Disconnect() failed and never cleared it
            self._save_last_connected(mac)
            await self._watch_device(mac)
            log.info(f"connected {mac}")
            result.set_result(OperationResult(True, "Connected"))
        except asyncio.TimeoutError:
            # Abandoning our local await isn't enough - BlueZ keeps paging the
            # device, and every new connect is rejected with InProgress
            # "br-connection-busy" until it gives up on its own (seen on
            # hardware right after the startup auto-reconnect timed out).
            # Device1.Disconnect() is BlueZ's documented way to cancel a
            # pending connect, same idea as CancelPairing() for Pair().
            log.warning(f"connect to {mac} timed out, cancelling the pending attempt")
            try:
                device = await self._proxy(_mac_to_path(mac), "org.bluez.Device1")
                await asyncio.wait_for(device.call_disconnect(), timeout=SHORT_OP_TIMEOUT)
            except Exception as cancel_err:
                log.warning(f"cancelling connect to {mac} failed: {cancel_err!r}")
            result.set_result(OperationResult(False, "Not in range", "page_timeout"))
        except DBusError as e:
            kind = _classify_error(e)
            log.warning(f"connect failed on {mac}: {e.type}: {e.text} (classified as {kind})")
            # Auth stalls (stale Trusted, 3.2) and other transient failures
            # both get one retry after a short backoff - hardware testing
            # showed "br-connection-create-socket" right after a disconnect,
            # presumably the previous transport's socket not fully torn
            # down yet, which a brief pause and retry resolved.
            if kind not in ("page_timeout", "profile_unavailable") and not _retried:
                log.info(f"retrying connect to {mac} after {kind} ({CONNECT_RETRY_DELAY}s backoff)")
                await asyncio.sleep(CONNECT_RETRY_DELAY)
                await self._connect_async(mac, timeout, result, _retried=True)
                return
            result.set_result(OperationResult(False, _ERROR_MESSAGES[kind], kind))
        except InterfaceNotFoundError:
            # The Device1 object for this mac doesn't exist on the bus at
            # all - most likely a stale persisted "last connected" mac
            # pointing at a device that was removed/unpaired outside the
            # app's own unpair flow (which clears it). Retrying won't help
            # since the object genuinely isn't there; clear the stale state
            # so this doesn't get retried on every future startup too.
            log.warning(f"connect failed: {mac} has no Device1 object (not paired/unknown to BlueZ)")
            self._clear_last_connected_if_matches(mac)
            result.set_result(OperationResult(False, "Not paired", "not_found"))
        except Exception as e:
            log.warning(f"connect failed: {e!r}")
            result.set_result(OperationResult(False, "Connection failed", "unknown"))

    def request_disconnect(self, mac):
        """Disconnect (but keep paired/trusted) `mac`. Returns a Future[OperationResult]."""
        result = Future()
        if self._loop is None:
            result.set_result(OperationResult(False, "Bluetooth unavailable", "profile_unavailable"))
            return result
        asyncio.run_coroutine_threadsafe(self._disconnect_async(mac, result), self._loop)
        return result

    def disconnect_all(self, timeout=SHORT_OP_TIMEOUT):
        """Disconnect whichever device is currently connected, if any.
        Blocks until done (or `timeout`) rather than returning a pollable
        Future - meant for app shutdown, where there's no main loop left
        running to poll it."""
        state = self.get_connection_state()
        if not state.connected or not state.mac:
            return
        log.info(f"disconnecting {state.mac} for shutdown")
        future = self.request_disconnect(state.mac)
        try:
            future.result(timeout=timeout + 2.0)
        except Exception as e:
            log.warning(f"disconnect_all failed: {e!r}")

    async def _disconnect_async(self, mac, result):
        try:
            device = await self._proxy(_mac_to_path(mac), "org.bluez.Device1")
            log.info(f"Device1.Disconnect() {mac}")
            self._disconnect_requested.add(mac)
            await asyncio.wait_for(device.call_disconnect(), timeout=SHORT_OP_TIMEOUT)
            self._set_connection_state(mac, None, False)
            log.info(f"disconnected {mac}")
            result.set_result(OperationResult(True, "Disconnected"))
        except asyncio.TimeoutError:
            log.warning(f"disconnect from {mac} timed out")
            result.set_result(OperationResult(False, "Disconnect failed", "unknown"))
        except DBusError as e:
            kind = _classify_error(e)
            log.warning(f"disconnect failed on {mac}: {e.type}: {e.text} (classified as {kind})")
            result.set_result(OperationResult(False, "Disconnect failed", kind))
        except Exception as e:
            log.warning(f"disconnect failed: {e!r}")
            result.set_result(OperationResult(False, "Disconnect failed", "unknown"))

    def request_unpair(self, mac):
        """Unpair (forget) `mac` entirely - removes the bond, trust, and
        cached services, matching `bluetoothctl remove`. Returns a
        Future[OperationResult]."""
        result = Future()
        if self._loop is None:
            result.set_result(OperationResult(False, "Bluetooth unavailable", "profile_unavailable"))
            return result
        asyncio.run_coroutine_threadsafe(self._unpair_async(mac, result), self._loop)
        return result

    async def _unpair_async(self, mac, result):
        try:
            adapter = await self._proxy(ADAPTER_PATH, "org.bluez.Adapter1")
            # RemoveDevice deletes the Device1 object entirely (bond, trust,
            # cached services) - this IS the unpair operation in BlueZ,
            # there's no separate "just clear Paired" call.
            log.info(f"Adapter1.RemoveDevice() {mac}")
            await asyncio.wait_for(adapter.call_remove_device(_mac_to_path(mac)), timeout=SHORT_OP_TIMEOUT)
            self._unwatch_device(mac)
            with self._connection_lock:
                if self._connection_state.mac == mac:
                    self._connection_state = ConnectionState()
            self._clear_last_connected_if_matches(mac)
            log.info(f"unpaired {mac}")
            result.set_result(OperationResult(True, "Unpaired"))
        except asyncio.TimeoutError:
            log.warning(f"unpair of {mac} timed out")
            result.set_result(OperationResult(False, "Unpair failed", "unknown"))
        except DBusError as e:
            kind = _classify_error(e)
            log.warning(f"unpair failed on {mac}: {e.type}: {e.text} (classified as {kind})")
            result.set_result(OperationResult(False, "Unpair failed", kind))
        except Exception as e:
            log.warning(f"unpair failed: {e!r}")
            result.set_result(OperationResult(False, "Unpair failed", "unknown"))

    # -- connection state / spontaneous reconnect tracking ----------------

    def get_connection_state(self):
        with self._connection_lock:
            return ConnectionState(**vars(self._connection_state))

    def _set_connection_state(self, mac, name, connected):
        with self._connection_lock:
            self._connection_state = ConnectionState(mac=mac, name=name, connected=connected)

    async def _watch_device(self, mac):
        """Subscribe to Connected changes on this device so drops and the
        AirPods' own spontaneous reconnects (integration doc, section 4)
        are picked up without polling. Once-only per mac per app run."""
        if mac in self._watched_macs:
            return
        self._watched_macs.add(mac)

        path = _mac_to_path(mac)
        props = await self._props(path)

        def on_properties_changed(interface, changed, invalidated):
            if interface != "org.bluez.Device1" or "Connected" not in changed:
                return
            connected = changed["Connected"].value
            with self._connection_lock:
                name = self._connection_state.name if self._connection_state.mac == mac else None
                was_connected = self._connection_state.connected
            if connected:
                log.info(f"{mac} ({name}) Connected -> true")
            elif mac in self._disconnect_requested:
                self._disconnect_requested.discard(mac)
                log.info(f"{mac} ({name}) Connected -> false (requested)")
            elif was_connected:
                log.warning(f"{mac} ({name}) Connected -> false (UNEXPECTED - link dropped)")
            self._set_connection_state(mac, name, connected)
            if connected:
                self._save_last_connected(mac)

        props.on_properties_changed(on_properties_changed)
        self._watch_handles[mac] = (props, on_properties_changed)

    def _unwatch_device(self, mac):
        """Undo _watch_device. Needed before unpair: RemoveDevice deletes
        the Device1 object, but a later re-pair recreates a new object at
        the same path, and a stale match rule from before removal would
        otherwise also fire for that new object (same path/interface/signal),
        double-invoking the callback."""
        self._watched_macs.discard(mac)
        handle = self._watch_handles.pop(mac, None)
        if handle:
            props, callback = handle
            try:
                props.off_properties_changed(callback)
            except Exception:
                pass

    # -- persistence ------------------------------------------------------

    def _save_last_connected(self, mac):
        try:
            self.state_file.parent.mkdir(parents=True, exist_ok=True)
            self.state_file.write_text(json.dumps({"last_connected_mac": mac}))
        except OSError as e:
            log.warning(f"failed to save state: {e!r}")

    def _load_last_connected(self):
        try:
            data = json.loads(self.state_file.read_text())
            return data.get("last_connected_mac")
        except (OSError, json.JSONDecodeError):
            return None

    def _clear_last_connected_if_matches(self, mac):
        if self._load_last_connected() != mac:
            return
        try:
            self.state_file.unlink()
        except OSError:
            pass
