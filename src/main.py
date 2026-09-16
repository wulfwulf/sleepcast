"""
Main Sleepcast application - File Browser and Playback Menu.
"""

import time
from pathlib import Path
from enum import Enum

from display import Display
from file_browser import FileBrowser
from menu_renderer import FileBrowserUI, PlaybackUI, SimpleMenuUI
from input_handler import GamePi13InputHandler, ButtonAction
from player import AudioPlayer
from simple_menu import SimpleMenu, MenuOption


class MenuState(Enum):
    """Application menu states."""
    MAIN_MENU = "main_menu"
    FILE_BROWSER = "file_browser"
    BLUETOOTH = "bluetooth"
    PLAYBACK = "playback"


class SleepcastApp:
    """Main application handling file browser and playback menus."""

    SCROLL_REDRAW_INTERVAL = 0.05  # seconds between redraws while scrolling long text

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

        # Initialize UI renderers
        self.menu_ui = SimpleMenuUI()
        self.browser_ui = FileBrowserUI()
        self.playback_ui = PlaybackUI()

        # State management
        self.state = MenuState.MAIN_MENU
        self.running = True
        self.needs_redraw = True
        self.volume_adjustment_time = None
        self.last_playback_update = 0
        self.last_scroll_check = 0
        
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
                print(f"Selected: {option.label} (not implemented yet)")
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
            print("CANCEL pressed - Exiting")
            self.running = False
        elif self.state == MenuState.BLUETOOTH:
            print("CANCEL pressed - Returning to main menu")
            self.state = MenuState.MAIN_MENU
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
    
    def _current_selection_needs_scroll(self):
        """Whether the active menu's selected item currently needs animated scrolling."""
        if self.state == MenuState.MAIN_MENU:
            return self.menu_ui.needs_scroll_redraw(self.main_menu)
        elif self.state == MenuState.BLUETOOTH:
            return self.menu_ui.needs_scroll_redraw(self.bluetooth_menu)
        elif self.state == MenuState.FILE_BROWSER:
            return self.browser_ui.needs_scroll_redraw(self.browser)
        return False

    def _start_playback(self, file_path):
        """Start playback of a file."""
        try:
            self.player.load_file(file_path)
            self.state = MenuState.PLAYBACK
            self.last_playback_update = time.time()
            self.needs_redraw = True
        except Exception as e:
            print(f"Error loading file: {e}")
    
    def _stop_playback(self):
        """Stop playback and clean up."""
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

                time.sleep(0.01)  # Small sleep to prevent CPU spinning
        
        except KeyboardInterrupt:
            print("\nShutdown requested...")
        
        finally:
            self.cleanup()
    
    def cleanup(self):
        """Clean up resources."""
        print("Cleaning up...")
        self._stop_playback()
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