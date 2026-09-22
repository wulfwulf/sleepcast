"""
Marquee-style scrolling for list item text that is too long to fit on screen.
"""

import time
from PIL import Image, ImageDraw


class ScrollState:
    """
    Tracks scroll timing for whichever list item is currently selected/hovered.
    One instance is meant to be reused across renders of a single scrollable list.
    """

    SCROLL_DELAY = 2.0     # seconds to wait before scrolling starts
    SCROLL_SPEED = 40.0    # pixels per second
    END_PAUSE = 1.0        # seconds paused at the end of the text before looping back

    def __init__(self):
        self.selected_key = None
        self.selected_since = time.time()

    def get_offset(self, key, max_offset):
        """
        Get the horizontal scroll offset (in pixels) for the item identified by `key`.
        Switching to a different key resets the scroll back to the start.

        Args:
            key: Identifier for the currently selected item (e.g. its path or value).
            max_offset: How far the text can scroll (text width minus visible width).
                Zero or negative means the text fits and shouldn't scroll.

        Returns:
            Horizontal offset in pixels to shift the text left by.
        """
        if key != self.selected_key:
            self.selected_key = key
            self.selected_since = time.time()

        if max_offset <= 0:
            return 0

        elapsed = time.time() - self.selected_since
        scroll_duration = max_offset / self.SCROLL_SPEED
        cycle = self.SCROLL_DELAY + scroll_duration + self.END_PAUSE
        phase = elapsed % cycle

        if phase < self.SCROLL_DELAY:
            return 0
        elif phase < self.SCROLL_DELAY + scroll_duration:
            return (phase - self.SCROLL_DELAY) * self.SCROLL_SPEED
        else:
            return max_offset


def draw_clipped_text(base_image, box, text, font, fill, bg, offset=0):
    """
    Draw text clipped to a rectangular box, scrolled left by `offset` pixels.

    Args:
        base_image: PIL Image to paste onto
        box: (x0, y0, x1, y1) clipping rectangle, also filled with `bg`
        text: string to draw
        font: PIL ImageFont
        fill: text color
        bg: background color for the box
        offset: horizontal scroll offset in pixels
    """
    x0, y0, x1, y1 = box
    layer = Image.new("RGB", (x1 - x0, y1 - y0), bg)
    layer_draw = ImageDraw.Draw(layer)
    layer_draw.text((2 - offset, 1), text, fill=fill, font=font)
    base_image.paste(layer, (x0, y0))
