"""
Generic selectable list menu, used for the main menu, Bluetooth menu, etc.
"""

from dataclasses import dataclass


@dataclass
class MenuOption:
    """A single selectable entry in a SimpleMenu."""
    label: str
    value: str
    is_folder: bool = True  # navigates to another menu (folder-colored) vs. a leaf entry like a device (file-colored)


class SimpleMenu:
    """Manages selection state for a static list of menu options."""

    def __init__(self, options):
        """
        Args:
            options: list of MenuOption
        """
        self.options = options
        self.selected_index = 0
        self.window_start = 0  # first visible option when the list overflows, see menu_renderer.py

    def get_options(self):
        """Get the list of menu options."""
        return self.options

    def get_selected(self):
        """Get the currently selected option, or None if there are no options."""
        if 0 <= self.selected_index < len(self.options):
            return self.options[self.selected_index]
        return None

    def set_options(self, options):
        """Replace the option list (e.g. a device list refreshing during a
        scan), keeping the selection on the same value if it's still
        present, otherwise clamping it back into range."""
        selected = self.get_selected()
        self.options = options
        if selected is not None:
            for i, option in enumerate(options):
                if option.value == selected.value:
                    self.selected_index = i
                    return
        self.selected_index = max(0, min(self.selected_index, len(options) - 1))

    def move_up(self):
        """Move selection up."""
        if self.options:
            self.selected_index = (self.selected_index - 1) % len(self.options)

    def move_down(self):
        """Move selection down."""
        if self.options:
            self.selected_index = (self.selected_index + 1) % len(self.options)
