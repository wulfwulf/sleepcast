"""
Main Sleepcast application - File Browser implementation (Step 1).
"""

import time
from pathlib import Path

from display import Display
from file_browser import FileBrowser
from menu_renderer import FileBrowserUI
from input_handler import GamePi13InputHandler, ButtonAction


class FileBrowserApp:
    """Main application for file browser functionality."""
    
    def __init__(self, music_directory=None):
        """
        Initialize the application.
        
        Args:
            music_directory: Path to music folder (defaults to library/)
        """
        # Initialize hardware
        self.display = Display()
        self.input_handler = GamePi13InputHandler()
        self.browser = FileBrowser(root_path=music_directory)
        self.ui = FileBrowserUI()
        
        # Setup input callbacks
        self.input_handler.on_action(ButtonAction.UP, self._on_up)
        self.input_handler.on_action(ButtonAction.DOWN, self._on_down)
        self.input_handler.on_action(ButtonAction.CONFIRM, self._on_confirm)
        self.input_handler.on_action(ButtonAction.CANCEL, self._on_cancel)
        
        # State
        self.running = True
        self.needs_redraw = True
    
    def _on_up(self):
        """Handle up button press."""
        print("UP pressed")
        self.browser.move_up()
        self.needs_redraw = True
    
    def _on_down(self):
        """Handle down button press."""
        print("DOWN pressed")
        self.browser.move_down()
        self.needs_redraw = True
    
    def _on_confirm(self):
        """Handle confirm/select button press."""
        item = self.browser.select()
        if item:
            print(f"Selected: {item.name}")
            if item.is_folder:
                print(f"Entering folder: {item.path}")
            else:
                print(f"Selected file: {item.path}")
        self.needs_redraw = True
    
    def _on_cancel(self):
        """Handle cancel/back button press."""
        print("CANCEL pressed")
        if self.browser.back():
            print("Going back...")
        else:
            print("At root directory, exiting...")
            self.running = False
        self.needs_redraw = True
    
    def update(self):
        """Update display if needed."""
        if self.needs_redraw:
            image = self.ui.render(self.browser)
            self.display.show(image)
            self.needs_redraw = False
    
    def run(self):
        """Main application loop."""
        print("Starting Sleepcast File Browser")
        print(f"Music directory: {self.browser.root_path}")
        print()
        
        try:
            # Initial render
            self.needs_redraw = True
            
            while self.running:
                self.update()
                time.sleep(0.01)  # Small sleep to prevent CPU spinning
        
        except KeyboardInterrupt:
            print("\nShutdown requested...")
        
        finally:
            self.cleanup()
    
    def cleanup(self):
        """Clean up resources."""
        print("Cleaning up...")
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
    
    parser = argparse.ArgumentParser(description="Sleepcast File Browser")
    parser.add_argument(
        "--music-dir",
        type=str,
        default=str(default_library),
        help=f"Path to music directory (default: {default_library})"
    )
    
    args = parser.parse_args()
    
    app = FileBrowserApp(music_directory=args.music_dir)
    app.run()


if __name__ == "__main__":
    main()