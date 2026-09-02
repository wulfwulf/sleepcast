"""
Backlight control for GamePi13 display.
Controls GPIO4 to toggle backlight power via external circuit.
"""

try:
    from gpiozero import DigitalOutputDevice
    GPIO_AVAILABLE = True
except ImportError:
    GPIO_AVAILABLE = False


class BacklightControl:
    """Controls backlight power via GPIO4."""
    
    BACKLIGHT_PIN = 4
    
    def __init__(self):
        """Initialize backlight control."""
        self.gpio = None
        self.is_on = True
        self._setup_gpio()
    
    def _setup_gpio(self):
        """Initialize GPIO4 as output."""
        if not GPIO_AVAILABLE:
            print("GPIO not available, backlight control disabled")
            return
        
        try:
            self.gpio = DigitalOutputDevice(self.BACKLIGHT_PIN)
            # Set to on by default
            self.gpio.on()
            print("Backlight control initialized on GPIO4")
        except Exception as e:
            print(f"Warning: Could not initialize backlight GPIO: {e}")
    
    def toggle(self):
        """Toggle backlight on/off."""
        if self.gpio:
            if self.is_on:
                self.gpio.off()
            else:
                self.gpio.on()
            self.is_on = not self.is_on
            print(f"Backlight toggled: {'ON' if self.is_on else 'OFF'}")
    
    def on(self):
        """Turn backlight on."""
        if self.gpio and not self.is_on:
            self.gpio.on()
            self.is_on = True
            print("Backlight ON")
    
    def off(self):
        """Turn backlight off."""
        if self.gpio and self.is_on:
            self.gpio.off()
            self.is_on = False
            print("Backlight OFF")
    
    def close(self):
        """Clean up GPIO resources."""
        if self.gpio:
            self.gpio.close()
