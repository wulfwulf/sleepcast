"""
Generic selectable list menu, used for the main menu, Bluetooth menu, etc.
"""

from dataclasses import dataclass


@dataclass
class MenuOption:
    """A single selectable entry in a SimpleMenu."""
    label: str
    value: str


class SimpleMenu:
    """Manages selection state for a static list of menu options."""

    def __init__(self, options):
        """
        Args:
            options: list of MenuOption
        """
        self.options = options
        self.selected_index = 0

    def get_options(self):
        """Get the list of menu options."""
        return self.options

    def get_selected(self):
        """Get the currently selected option, or None if there are no options."""
        if 0 <= self.selected_index < len(self.options):
            return self.options[self.selected_index]
        return None

    def move_up(self):
        """Move selection up."""
        if self.options:
            self.selected_index = (self.selected_index - 1) % len(self.options)

    def move_down(self):
        """Move selection down."""
        if self.options:
            self.selected_index = (self.selected_index + 1) % len(self.options)
