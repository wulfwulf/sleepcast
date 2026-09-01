import mmap
import time

import numpy as np
from PIL import Image, ImageDraw, ImageFont
from gpiozero import Button


# ============================================================
# GamePi13 configuration
# ============================================================

WIDTH = 240
HEIGHT = 240
FRAMEBUFFER = "/dev/fb1"

BUTTONS = {
    "UP": 5,
    "DOWN": 6,
    "LEFT": 16,
    "RIGHT": 13,
    "A": 21,
    "B": 20,
    "X": 15,
    "Y": 12,
    "L": 23,
    "R": 14,
    "SELECT": 19,
    "START": 26,
}


# ============================================================
# Display
# ============================================================

class GamePi13Display:
    def __init__(self, framebuffer=FRAMEBUFFER):
        self.width = WIDTH
        self.height = HEIGHT

        self.size = self.width * self.height * 2

        # Open framebuffer once and keep it open.
        self.file = open(framebuffer, "r+b")

        # Map the framebuffer into memory.
        self.buffer = mmap.mmap(
            self.file.fileno(),
            self.size,
        )

    def show(self, image):
        """
        Display a Pillow RGB image on the GamePi13.

        Pillow image:
            RGB888

        Framebuffer:
            RGB565
        """

        if image.size != (self.width, self.height):
            image = image.resize(
                (self.width, self.height)
            )

        # Convert Pillow image to a NumPy array.
        rgb = np.asarray(image, dtype=np.uint8)

        # Extract RGB channels.
        r = rgb[:, :, 0].astype(np.uint16)
        g = rgb[:, :, 1].astype(np.uint16)
        b = rgb[:, :, 2].astype(np.uint16)

        # Convert RGB888 -> RGB565.
        rgb565 = (
            ((r >> 3) << 11)
            | ((g >> 2) << 5)
            | (b >> 3)
        )

        # Convert to little-endian 16-bit bytes.
        data = rgb565.astype("<u2").tobytes()

        # Write directly into the framebuffer.
        self.buffer.seek(0)
        self.buffer.write(data)
        self.buffer.flush()

    def clear(self):
        """Clear the display to black."""

        image = Image.new(
            "RGB",
            (self.width, self.height),
            "black",
        )

        self.show(image)

    def close(self):
        """Close the framebuffer."""

        self.buffer.close()
        self.file.close()


# ============================================================
# UI
# ============================================================

def create_screen(last_button):
    """
    Create the current GamePi13 UI.
    """

    image = Image.new(
        "RGB",
        (WIDTH, HEIGHT),
        "black",
    )

    draw = ImageDraw.Draw(image)

    font = ImageFont.load_default()

    # Title
    draw.text(
        (10, 10),
        "GamePi13",
        fill="white",
        font=font,
    )

    draw.text(
        (10, 35),
        "Button test",
        fill="white",
        font=font,
    )

    # Last button
    draw.text(
        (10, 80),
        "Last button:",
        fill="white",
        font=font,
    )

    draw.text(
        (10, 105),
        last_button,
        fill="white",
        font=font,
    )

    # Instructions
    draw.text(
        (10, 170),
        "Press a button...",
        fill="white",
        font=font,
    )

    draw.text(
        (10, 195),
        "Ctrl+C to exit",
        fill="white",
        font=font,
    )

    return image


# ============================================================
# Main
# ============================================================

def main():

    print("GamePi13 button test")
    print("--------------------")
    print("Press buttons on the GamePi13.")
    print("Press Ctrl+C to exit.")
    print()

    # --------------------------------------------------------
    # Display
    # --------------------------------------------------------

    display = GamePi13Display()

    # --------------------------------------------------------
    # Button state
    # --------------------------------------------------------

    state = {
        "last_button": "None",
    }

    def button_pressed(name):
        """
        GPIO callback.

        IMPORTANT:
        Do not render the display here.

        This callback only updates application state.
        """

        state["last_button"] = name

        print(f"{name} pressed")

    # Create buttons.
    buttons = {
        name: Button(gpio)
        for name, gpio in BUTTONS.items()
    }

    # Register callbacks.
    for name, button in buttons.items():
        button.when_pressed = (
            lambda name=name: button_pressed(name)
        )

    # --------------------------------------------------------
    # Initial screen
    # --------------------------------------------------------

    display.show(
        create_screen(state["last_button"])
    )

    last_rendered_button = state["last_button"]

    # --------------------------------------------------------
    # Main loop
    # --------------------------------------------------------

    try:

        while True:

            current_button = state["last_button"]

            # Only redraw if the UI has actually changed.
            if current_button != last_rendered_button:

                display.show(
                    create_screen(current_button)
                )

                last_rendered_button = current_button

            # Small sleep prevents unnecessary CPU usage.
            time.sleep(0.01)

    except KeyboardInterrupt:

        print("\nExiting...")

    finally:

        display.clear()
        display.close()

        for button in buttons.values():
            button.close()


if __name__ == "__main__":
    main()

