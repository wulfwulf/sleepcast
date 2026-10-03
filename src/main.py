"""
Main Sleepcast application - File Browser and Playback Menu.
"""

import subprocess
import time
from pathlib import Path
from enum import Enum

from battery import BatteryMonitor
from bluetooth_manager import BluetoothManager
from display import Display
from file_browser import FileBrowser
from menu_renderer import BatteryIndicatorUI, FileBrowserUI, PlaybackUI, SimpleMenuUI, StatusPopupUI, ToastUI
from input_handler import GamePi13InputHandler, ButtonAction
from player import AudioPlayer
from simple_menu import SimpleMenu, MenuOption


class MenuState(Enum):
    """Application menu states."""
    MAIN_MENU = "main_menu"
    FILE_BROWSER = "file_browser"
    BLUETOOTH = "bluetooth"
    BLUETOOTH_PAIR = "bluetooth_pair"
    BLUETOOTH_KNOWN = "bluetooth_known"
    PLAYBACK = "playback"


class SleepcastApp:
    """Main application handling file browser and playback menus."""

    SCROLL_REDRAW_INTERVAL = 0.05  # seconds between redraws while scrolling long text
    BT_CHECK_INTERVAL = 0.1        # seconds between Bluetooth state polls
    BT_POPUP_CLOSE_DELAY = 1.5     # seconds a pair/connect result stays up before auto-closing
    BT_TOAST_DURATION = 2.5        # seconds the auto-reconnect result toast stays up
    BATTERY_CHECK_INTERVAL = 5.0   # seconds between battery readings
    LOW_BATTERY_POPUP_DURATION = 3.0  # seconds "Battery low" shows before shutting down

    def __init__(self, music_directory=None):
        """
        Initialize the application.

        Args:
            music_directory: Path to music folder (defaults to library/)
        """
        # Initialize hardware
        self.display = Display()
        self.input_handler = GamePi13InputHandler()

        # Initialize browser and player
        self.browser = FileBrowser(root_path=music_directory)
        self.player = AudioPlayer()

        # Initialize menus
        self.main_menu = SimpleMenu(options=[
            MenuOption(label="Files", value="files"),
            MenuOption(label="Bluetooth", value="bluetooth"),
        ])
        self.bluetooth_menu = SimpleMenu(options=[
            MenuOption(label="Pair New Device", value="pair"),
            MenuOption(label="Connect to Known Device", value="connect"),
        ])
        self.bluetooth_pair_menu = SimpleMenu(options=[])
        self.bluetooth_known_menu = SimpleMenu(options=[])
        # mac -> DeviceInfo for whichever list is currently shown, so a
        # CONFIRM press knows whether to pair/unpair or connect/disconnect
        # without another (possibly blocking) manager call.
        self.bluetooth_pair_devices = {}
        self.bluetooth_known_devices = {}

        # Initialize UI renderers
        self.menu_ui = SimpleMenuUI()
        self.browser_ui = FileBrowserUI()
        self.playback_ui = PlaybackUI()
        self.status_popup_ui = StatusPopupUI()
        self.toast_ui = ToastUI()
        self.battery_ui = BatteryIndicatorUI()

        # Battery (UPS HAT over I2C, see battery.py). First reading right away
        # so the indicator isn't blank on the first frame.
        self.battery = BatteryMonitor()
        self.battery.sample()
        # Set once the battery is critically low: the time the "Battery low"
        # popup went up. The app exits LOW_BATTERY_POPUP_DURATION later and
        # powers the Pi off after cleanup (see run()).
        self.low_battery_shutdown_time = None
        self.power_off_requested = False

        # Bluetooth manager (BlueZ over D-Bus, see bluetooth_manager.py)
        project_root = Path(__file__).parent.parent
        self.bluetooth_manager = BluetoothManager(state_file=project_root / "state" / "bluetooth.json")
        self.bluetooth_manager.start()

        # Bluetooth popup ("Pairing with X..." / "Connecting to X...") and
        # the small auto-reconnect result toast - see _update_bluetooth()
        self.bt_popup = None
        self.bt_toast = None
        # Auto-reconnect to the last connected device stands in for "wake from
        # sleep" until sleep mode is implemented; kicked off silently here.
        self._startup_reconnect_op = self.bluetooth_manager.request_connect_last_known()

        # State management
        self.state = MenuState.MAIN_MENU
        self.running = True
        self.needs_redraw = True
        self.volume_adjustment_time = None
        self.last_playback_update = 0
        self.last_scroll_check = 0
        self.last_bt_check = 0
        self.last_battery_check = time.time()

        # Setup input callbacks
        self._setup_input_handlers()
    
    def _setup_input_handlers(self):
        """Register callbacks for button actions."""
        self.input_handler.on_action(ButtonAction.UP, self._on_up)
        self.input_handler.on_action(ButtonAction.DOWN, self._on_down)
        self.input_handler.on_action(ButtonAction.LEFT, self._on_left)
        self.input_handler.on_action(ButtonAction.RIGHT, self._on_right)
        self.input_handler.on_action(ButtonAction.CONFIRM, self._on_confirm)
        self.input_handler.on_action(ButtonAction.CANCEL, self._on_cancel)
        self.input_handler.on_action(ButtonAction.EXIT, self._on_exit)
    
    def _on_up(self):
        """Handle up button press."""
        if self.state == MenuState.MAIN_MENU:
            print("UP pressed")
            self.main_menu.move_up()
            self.needs_redraw = True
        elif self.state == MenuState.BLUETOOTH:
            print("UP pressed")
            self.bluetooth_menu.move_up()
            self.needs_redraw = True
        elif self.state == MenuState.BLUETOOTH_PAIR:
            if self.bt_popup is None:
                self.bluetooth_pair_menu.move_up()
                self.needs_redraw = True
        elif self.state == MenuState.BLUETOOTH_KNOWN:
            if self.bt_popup is None:
                self.bluetooth_known_menu.move_up()
                self.needs_redraw = True
        elif self.state == MenuState.FILE_BROWSER:
            print("UP pressed")
            self.browser.move_up()
            self.needs_redraw = True
        elif self.state == MenuState.PLAYBACK:
            print("UP pressed - Volume up")
            current_volume = self.player.get_volume()
            self.player.set_volume(current_volume + 10)
            self.volume_adjustment_time = time.time()
            self.needs_redraw = True
    
    def _on_down(self):
        """Handle down button press."""
        if self.state == MenuState.MAIN_MENU:
            print("DOWN pressed")
            self.main_menu.move_down()
            self.needs_redraw = True
        elif self.state == MenuState.BLUETOOTH:
            print("DOWN pressed")
            self.bluetooth_menu.move_down()
            self.needs_redraw = True
        elif self.state == MenuState.BLUETOOTH_PAIR:
            if self.bt_popup is None:
                self.bluetooth_pair_menu.move_down()
                self.needs_redraw = True
        elif self.state == MenuState.BLUETOOTH_KNOWN:
            if self.bt_popup is None:
                self.bluetooth_known_menu.move_down()
                self.needs_redraw = True
        elif self.state == MenuState.FILE_BROWSER:
            print("DOWN pressed")
            self.browser.move_down()
            self.needs_redraw = True
        elif self.state == MenuState.PLAYBACK:
            print("DOWN pressed - Volume down")
            current_volume = self.player.get_volume()
            self.player.set_volume(current_volume - 10)
            self.volume_adjustment_time = time.time()
            self.needs_redraw = True
    
    def _on_left(self):
        """Handle left button press."""
        if self.state == MenuState.PLAYBACK:
            print("LEFT pressed - Skip backward")
            self.player.skip_backward()
            self.needs_redraw = True
    
    def _on_right(self):
        """Handle right button press."""
        if self.state == MenuState.PLAYBACK:
            print("RIGHT pressed - Skip forward")
            self.player.skip_forward()
            self.needs_redraw = True
    
    def _on_confirm(self):
        """Handle confirm/select button press."""
        if self.state == MenuState.MAIN_MENU:
            option = self.main_menu.get_selected()
            if option:
                print(f"Selected: {option.label}")
                if option.value == "files":
                    self.state = MenuState.FILE_BROWSER
                elif option.value == "bluetooth":
                    self.state = MenuState.BLUETOOTH
            self.needs_redraw = True
        elif self.state == MenuState.BLUETOOTH:
            option = self.bluetooth_menu.get_selected()
            if option:
                if option.value == "pair":
                    self._enter_bluetooth_pair()
                elif option.value == "connect":
                    self._enter_bluetooth_known()
        elif self.state == MenuState.BLUETOOTH_PAIR:
            if self.bt_popup is None:
                option = self.bluetooth_pair_menu.get_selected()
                device = self.bluetooth_pair_devices.get(option.value) if option else None
                if device:
                    mode = "unpair" if device.paired else "pair"
                    self._start_bt_operation(mode=mode, mac=device.mac, name=device.name)
        elif self.state == MenuState.BLUETOOTH_KNOWN:
            if self.bt_popup is None:
                option = self.bluetooth_known_menu.get_selected()
                device = self.bluetooth_known_devices.get(option.value) if option else None
                if device:
                    mode = "disconnect" if device.connected else "connect"
                    self._start_bt_operation(mode=mode, mac=device.mac, name=device.name)
        elif self.state == MenuState.FILE_BROWSER:
            item = self.browser.select()
            if item:
                print(f"Selected: {item.name}")
                if item.is_folder:
                    print(f"Entering folder: {item.path}")
                else:
                    print(f"Starting playback: {item.path}")
                    self._start_playback(item.path)
            self.needs_redraw = True
        elif self.state == MenuState.PLAYBACK:
            print("CONFIRM pressed - Toggle play/pause")
            self.player.toggle_pause()
            self.needs_redraw = True
    
    def _on_cancel(self):
        """Handle cancel/back button press."""
        if self.state == MenuState.MAIN_MENU:
            # Nothing to go back to - exiting takes Select + Start instead
            # (see _on_exit), so a quick extra tap of B can't close the app.
            pass
        elif self.state == MenuState.BLUETOOTH:
            print("CANCEL pressed - Returning to main menu")
            self.state = MenuState.MAIN_MENU
            self.needs_redraw = True
        elif self.state == MenuState.BLUETOOTH_PAIR:
            if self.bt_popup is None:
                print("CANCEL pressed - Returning to Bluetooth menu")
                self.bluetooth_manager.stop_discovery()
                self.state = MenuState.BLUETOOTH
                self.needs_redraw = True
        elif self.state == MenuState.BLUETOOTH_KNOWN:
            if self.bt_popup is None:
                print("CANCEL pressed - Returning to Bluetooth menu")
                self.state = MenuState.BLUETOOTH
                self.needs_redraw = True
        elif self.state == MenuState.FILE_BROWSER:
            print("CANCEL pressed")
            if self.browser.back():
                print("Going back...")
            else:
                print("At root directory, returning to main menu...")
                self.state = MenuState.MAIN_MENU
            self.needs_redraw = True
        elif self.state == MenuState.PLAYBACK:
            print("CANCEL pressed - Exiting playback")
            self._stop_playback()
            self.state = MenuState.FILE_BROWSER
            self.needs_redraw = True
    
    def _on_exit(self):
        """Handle Select + Start pressed together: exit, from the main menu only."""
        if self.state == MenuState.MAIN_MENU:
            print("SELECT + START pressed - Exiting")
            self.running = False

    def _current_selection_needs_scroll(self):
        """Whether the active menu's selected item currently needs animated scrolling."""
        if self.state == MenuState.MAIN_MENU:
            return self.menu_ui.needs_scroll_redraw(self.main_menu)
        elif self.state == MenuState.BLUETOOTH:
            return self.menu_ui.needs_scroll_redraw(self.bluetooth_menu)
        elif self.state == MenuState.BLUETOOTH_PAIR:
            return self.menu_ui.needs_scroll_redraw(self.bluetooth_pair_menu)
        elif self.state == MenuState.BLUETOOTH_KNOWN:
            return self.menu_ui.needs_scroll_redraw(self.bluetooth_known_menu)
        elif self.state == MenuState.FILE_BROWSER:
            return self.browser_ui.needs_scroll_redraw(self.browser)
        return False

    @staticmethod
    def _device_label(device, is_positive):
        """Menu label for a device entry: a checkmark/cross-style prefix
        showing paired (Pair New Device list) or connected (Known Devices
        list) status, per the Sleep-cast.md Bluetooth spec.

        Real checkmark/cross glyphs (U+2713/U+2717) aren't in the bundled
        JetBrainsMono font - it falls back to .notdef (a hollow box) for
        both, confirmed via the font's cmap table. Filled vs. hollow square
        (U+25A0/U+25A1) are actually present, with real ink verified by
        rendering both to a bitmap and checking pixel coverage.
        """
        icon = "■" if is_positive else "□"
        return f"{icon} {device.name}"

    def _enter_bluetooth_pair(self):
        """Enter the Pair New Device menu and start scanning."""
        print("Selected: Pair New Device")
        self.bluetooth_pair_devices = {}
        self.bluetooth_pair_menu.set_options([])
        self.bluetooth_manager.start_discovery()
        self.state = MenuState.BLUETOOTH_PAIR
        self.needs_redraw = True

    def _enter_bluetooth_known(self):
        """Enter the Connect to Known Device menu, listing paired devices."""
        print("Selected: Connect to Known Device")
        self._refresh_known_devices()
        self.state = MenuState.BLUETOOTH_KNOWN
        self.needs_redraw = True

    def _refresh_known_devices(self):
        """Reload the known/paired device list from BlueZ. A device that's
        been unpaired (from the Pair New Device menu) simply won't be
        Paired anymore, so it naturally drops out of this list."""
        devices = self.bluetooth_manager.get_known_devices()
        self.bluetooth_known_devices = {d.mac: d for d in devices}
        self.bluetooth_known_menu.set_options([
            MenuOption(label=self._device_label(d, d.connected), value=d.mac, is_folder=False) for d in devices
        ])

    def _start_bt_operation(self, mode, mac, name):
        """Kick off a pair/unpair/connect/disconnect request and show its
        progress popup.

        Args:
            mode: "pair", "unpair", "connect", or "disconnect"
            mac: target device's MAC address
            name: target device's display name, for the popup text
        """
        print(f"Selected: {name} ({mode})")
        if mode == "pair":
            operation = self.bluetooth_manager.request_pair(mac)
            message = f"Pairing with {name}..."
        elif mode == "unpair":
            operation = self.bluetooth_manager.request_unpair(mac)
            message = f"Unpairing {name}..."
        elif mode == "connect":
            operation = self.bluetooth_manager.request_connect(mac)
            message = f"Connecting to {name}..."
        else:
            operation = self.bluetooth_manager.request_disconnect(mac)
            message = f"Disconnecting {name}..."

        self.bt_popup = {
            "operation": operation,
            "phase": "in_progress",
            "message": message,
            "result_time": None,
        }
        self.needs_redraw = True

    def _update_bluetooth(self):
        """Poll Bluetooth manager state: pair/connect popup progress, the
        live discovered-device list, and the startup auto-reconnect result.
        Called on a throttled timer from run(), not every loop tick.
        """
        now = time.time()

        if self._startup_reconnect_op is not None and self._startup_reconnect_op.done():
            result = self._startup_reconnect_op.result()
            self._startup_reconnect_op = None
            self.bt_toast = {
                "message": "Connected" if result.success else result.message,
                "start_time": now,
            }
            self.needs_redraw = True

        if self.bt_toast is not None:
            if now - self.bt_toast["start_time"] >= self.BT_TOAST_DURATION:
                self.bt_toast = None
            self.needs_redraw = True

        if self.bt_popup is not None:
            if self.bt_popup["phase"] == "in_progress":
                operation = self.bt_popup["operation"]
                if operation.done():
                    result = operation.result()
                    self.bt_popup["phase"] = "success" if result.success else "error"
                    self.bt_popup["message"] = result.message
                    self.bt_popup["result_time"] = now
                    if self.state == MenuState.BLUETOOTH_KNOWN:
                        self._refresh_known_devices()
            elif now - self.bt_popup["result_time"] >= self.BT_POPUP_CLOSE_DELAY:
                self.bt_popup = None
            self.needs_redraw = True

        if self.state == MenuState.BLUETOOTH_PAIR and self.bt_popup is None:
            devices = self.bluetooth_manager.get_discovered_devices()
            self.bluetooth_pair_devices = {d.mac: d for d in devices}
            self.bluetooth_pair_menu.set_options([
                MenuOption(label=self._device_label(d, d.paired), value=d.mac, is_folder=False) for d in devices
            ])
            self.needs_redraw = True

    def _update_battery(self):
        """Take a battery reading, and start the graceful low-battery shutdown
        if it's critically low. Called on a throttled timer from run()."""
        if self.battery.sample():
            self.needs_redraw = True

        if self.low_battery_shutdown_time is None and self.battery.is_critically_low():
            print(f"Battery at {self.battery.percent}% - shutting down")
            self.low_battery_shutdown_time = time.time()
            self.needs_redraw = True

    @staticmethod
    def _power_off():
        """Power off the Pi. The app runs as a systemd user service, which
        isn't in an active login session, so polkit won't allow a plain
        `systemctl poweroff` - go through (passwordless) sudo instead."""
        print("Powering off")
        try:
            subprocess.run(["sudo", "-n", "systemctl", "poweroff"], check=False)
        except Exception as e:
            print(f"Power off failed: {e}")

    @staticmethod
    def _set_wifi_blocked(blocked):
        """
        Block or unblock the WiFi radio via rfkill.

        The Pi's onboard WiFi and Bluetooth share a single radio chip, and
        WiFi traffic (even just idle beacon/keepalive frames) can steal
        enough airtime from an active A2DP stream to cause audible stutter.
        WiFi isn't needed during playback, so it's turned off for the
        duration - this doesn't touch Bluetooth, which is a separate rfkill
        device. Best-effort: playback shouldn't fail just because rfkill
        isn't available or permitted.
        """
        try:
            subprocess.run(
                ["rfkill", "block" if blocked else "unblock", "wifi"],
                check=False, capture_output=True,
            )
        except Exception as e:
            print(f"rfkill {'block' if blocked else 'unblock'} wifi failed: {e}")

    def _start_playback(self, file_path):
        """Start playback of a file."""
        try:
            self.player.load_file(file_path)
            self.state = MenuState.PLAYBACK
            self.last_playback_update = time.time()
            self.needs_redraw = True
            self._set_wifi_blocked(True)
        except Exception as e:
            print(f"Error loading file: {e}")

    def _stop_playback(self):
        """Stop playback and clean up."""
        self._set_wifi_blocked(False)
        try:
            self.player.pause()
            self.player.stop()
        except:
            pass
    
    def update(self):
        """Update display if needed."""
        if not self.needs_redraw:
            return

        # Clear the flag before rendering (not after), so a button press that
        # arrives while this render is in flight sets a fresh request instead
        # of having it silently wiped out once this render completes.
        self.needs_redraw = False

        if self.state == MenuState.MAIN_MENU:
            image = self.menu_ui.render("Sleepcast", self.main_menu)
        elif self.state == MenuState.BLUETOOTH:
            image = self.menu_ui.render("Bluetooth", self.bluetooth_menu)
        elif self.state == MenuState.BLUETOOTH_PAIR:
            image = self.menu_ui.render(
                "Pair New Device", self.bluetooth_pair_menu,
                empty_text="Searching...",
            )
        elif self.state == MenuState.BLUETOOTH_KNOWN:
            image = self.menu_ui.render(
                "Known Devices", self.bluetooth_known_menu,
                empty_text="No known devices",
            )
        elif self.state == MenuState.FILE_BROWSER:
            image = self.browser_ui.render(self.browser)
        elif self.state == MenuState.PLAYBACK:
            # Check if volume popup should still be shown
            show_volume = False
            if self.volume_adjustment_time is not None:
                elapsed = time.time() - self.volume_adjustment_time
                if elapsed < self.playback_ui.VOLUME_POPUP_DURATION:
                    show_volume = True
                else:
                    self.volume_adjustment_time = None

            image = self.playback_ui.render(self.player, show_volume=show_volume)

        image = self.battery_ui.render_over(image, self.battery.percent)

        # The low-battery shutdown popup takes priority over everything.
        # Bluetooth pair/connect popup takes priority over the auto-reconnect
        # toast - they can't really both be showing in practice (the toast is
        # startup-only and short-lived), but keep this deterministic.
        if self.low_battery_shutdown_time is not None:
            image = self.status_popup_ui.render_over(image, "Battery low", "in_progress")
        elif self.bt_popup is not None:
            image = self.status_popup_ui.render_over(image, self.bt_popup["message"], self.bt_popup["phase"])
        elif self.bt_toast is not None:
            image = self.toast_ui.render_over(image, self.bt_toast["message"])

        self.display.show(image)
    
    def run(self):
        """Main application loop."""
        print("Starting Sleepcast")
        print(f"Music directory: {self.browser.root_path}")
        print()
        
        try:
            # Initial render
            self.needs_redraw = True
            
            while self.running:
                # Update display if needed
                self.update()
                
                # In playback mode, redraw every second to update time display
                if self.state == MenuState.PLAYBACK:
                    current_time = time.time()
                    if current_time - self.last_playback_update >= 1.0:
                        # Check if playback finished and exit to file browser
                        if self.player.is_playback_finished():
                            self._stop_playback()
                            self.state = MenuState.FILE_BROWSER
                            self.needs_redraw = True
                        else:
                            self.needs_redraw = True
                        
                        self.last_playback_update = current_time

                # Keep redrawing at a steady rate while the selected item's text is scrolling.
                # Throttle the (font-measuring) scroll check itself too, not just the redraw,
                # so it isn't run on every 10ms loop tick.
                else:
                    current_time = time.time()
                    if current_time - self.last_scroll_check >= self.SCROLL_REDRAW_INTERVAL:
                        self.last_scroll_check = current_time
                        if self._current_selection_needs_scroll():
                            self.needs_redraw = True

                # Poll Bluetooth manager state (popup/toast progress, live
                # discovered-device list) on its own throttled timer - this
                # runs regardless of menu state so the auto-reconnect toast
                # can appear wherever the user currently is.
                current_time = time.time()
                if current_time - self.last_bt_check >= self.BT_CHECK_INTERVAL:
                    self.last_bt_check = current_time
                    self._update_bluetooth()

                    # Low-battery shutdown: keep the popup's spinner animating
                    # (on this same throttled timer), then leave the loop -
                    # cleanup() stops playback and disconnects Bluetooth
                    # before the Pi is powered off below.
                    if self.low_battery_shutdown_time is not None:
                        if current_time - self.low_battery_shutdown_time >= self.LOW_BATTERY_POPUP_DURATION:
                            self.power_off_requested = True
                            self.running = False
                        else:
                            self.needs_redraw = True

                current_time = time.time()
                if current_time - self.last_battery_check >= self.BATTERY_CHECK_INTERVAL:
                    self.last_battery_check = current_time
                    self._update_battery()

                time.sleep(0.01)  # Small sleep to prevent CPU spinning
        
        except KeyboardInterrupt:
            print("\nShutdown requested...")
        
        finally:
            self.cleanup()
            if self.power_off_requested:
                self._power_off()
    
    def cleanup(self):
        """Clean up resources."""
        print("Cleaning up...")
        self._stop_playback()
        self.bluetooth_manager.disconnect_all()
        self.bluetooth_manager.stop()
        self.battery.close()
        self.display.clear()
        self.display.close()
        self.input_handler.close()
        print("Done!")


def main():
    """Entry point."""
    import argparse
    
    # Default to library folder in project root
    project_root = Path(__file__).parent.parent
    default_library = project_root / "library"
    
    parser = argparse.ArgumentParser(description="Sleepcast Audio Player")
    parser.add_argument(
        "--music-dir",
        type=str,
        default=str(default_library),
        help=f"Path to music directory (default: {default_library})"
    )
    
    args = parser.parse_args()
    
    app = SleepcastApp(music_directory=args.music_dir)
    app.run()


if __name__ == "__main__":
    main()