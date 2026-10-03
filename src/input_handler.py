"""
Input handling for buttons on GamePi13.
Supports both hardware (gpiozero) and simulated input for testing.
"""

from dataclasses import dataclass
from enum import Enum

try:
    from gpiozero import Button as GPIOButton
    GPIO_AVAILABLE = True
except ImportError:
    GPIO_AVAILABLE = False


class ButtonAction(Enum):
    """Button actions for the file browser."""
    UP = "up"
    DOWN = "down"
    LEFT = "left"
    RIGHT = "right"
    CONFIRM = "confirm"  # Enter a folder or select a file
    CANCEL = "cancel"    # Go back
    EXIT = "exit"        # Select + Start pressed together


@dataclass
class ButtonEvent:
    """Represents a button press event."""
    action: ButtonAction
    timestamp: float = 0.0


class GamePi13InputHandler:
    """Handles input from GamePi13 buttons using gpiozero."""
    
    # GamePi13 button GPIO mappings
    GPIO_PINS = {
        "UP": 5,
        "DOWN": 6,
        "LEFT": 16,
        "RIGHT": 13,
        "A": 21,        # Confirm
        "B": 20,        # Cancel
        "X": 15,
        "Y": 12,
        "L": 23,
        "R": 14,
        "SELECT": 19,
        "START": 26,
    }
    
    def __init__(self):
        self.buttons = {}
        self.callbacks = {}
        self._setup_buttons()
    
    def _setup_buttons(self):
        """Initialize GPIO buttons."""
        if not GPIO_AVAILABLE:
            print("GPIO not available, running in simulated mode")
            return
        
        try:
            # Navigation
            self.buttons["UP"] = GPIOButton(self.GPIO_PINS["UP"])
            self.buttons["UP"].when_pressed = lambda: self._button_pressed(ButtonAction.UP)
            
            self.buttons["DOWN"] = GPIOButton(self.GPIO_PINS["DOWN"])
            self.buttons["DOWN"].when_pressed = lambda: self._button_pressed(ButtonAction.DOWN)
            
            self.buttons["LEFT"] = GPIOButton(self.GPIO_PINS["LEFT"])
            self.buttons["LEFT"].when_pressed = lambda: self._button_pressed(ButtonAction.LEFT)
            
            self.buttons["RIGHT"] = GPIOButton(self.GPIO_PINS["RIGHT"])
            self.buttons["RIGHT"].when_pressed = lambda: self._button_pressed(ButtonAction.RIGHT)
            
            # Confirm (A button)
            self.buttons["CONFIRM"] = GPIOButton(self.GPIO_PINS["A"])
            self.buttons["CONFIRM"].when_pressed = lambda: self._button_pressed(ButtonAction.CONFIRM)
            
            # Cancel (B button)
            self.buttons["CANCEL"] = GPIOButton(self.GPIO_PINS["B"])
            self.buttons["CANCEL"].when_pressed = lambda: self._button_pressed(ButtonAction.CANCEL)

            # Exit combo (Select + Start): fires when either is pressed while
            # the other is already held, so the order doesn't matter
            self.buttons["SELECT"] = GPIOButton(self.GPIO_PINS["SELECT"])
            self.buttons["START"] = GPIOButton(self.GPIO_PINS["START"])
            self.buttons["SELECT"].when_pressed = lambda: self._combo_pressed("START")
            self.buttons["START"].when_pressed = lambda: self._combo_pressed("SELECT")

        except Exception as e:
            print(f"Warning: Could not initialize GPIO buttons: {e}")
            print("Running in simulated mode")
    
    def _button_pressed(self, action: ButtonAction):
        """Internal callback when a button is pressed."""
        if action in self.callbacks:
            self.callbacks[action]()
    
    def _combo_pressed(self, other_button):
        """Internal callback for half of the Select + Start combo."""
        if self.buttons[other_button].is_pressed:
            self._button_pressed(ButtonAction.EXIT)

    def on_action(self, action: ButtonAction, callback):
        """Register a callback for a button action."""
        self.callbacks[action] = callback
    
    def close(self):
        """Clean up GPIO resources."""
        for button in self.buttons.values():
            try:
                button.close()
            except:
                pass



