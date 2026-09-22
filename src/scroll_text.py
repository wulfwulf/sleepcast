"""
Marquee-style scrolling for list item text that is too long to fit on screen,
plus helpers for measuring/clipping that text cheaply.

Everything here assumes a fixed-width (monospace) font, since that's the
only kind the UI uses (JetBrains Mono): every character has the same advance
width, so callers measure the font once (`font.getlength("0")`) instead of
asking PIL to shape a whole string every time they need to know how wide it
is or which part of it is on-screen. That distinction matters on the Pi's
slow single-core CPU - repeatedly shaping a long, mostly off-screen file
name (once per scroll-check tick, and once per full string in an unclipped
draw call) was the source of visible input lag and scroll stutter in
folders with long file names.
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


def text_width(text, char_width):
    """Pixel width of `text` in a monospace font with the given per-character advance width."""
    return len(text) * char_width


def truncate_to_width(text, char_width, max_width):
    """
    Truncate `text` with a trailing ellipsis so it fits within `max_width`
    pixels, using simple arithmetic (monospace font) rather than measuring
    candidate strings through PIL.
    """
    if char_width <= 0 or text_width(text, char_width) <= max_width:
        return text

    max_chars = max(1, int(max_width // char_width))
    if max_chars <= 3:
        return text[:max_chars]
    return text[:max_chars - 3] + "..."


def visible_window(text, char_width, offset, box_width):
    """
    Return (visible_text, draw_x): the slice of `text` that actually falls
    within a viewport of `box_width` pixels scrolled `offset` pixels to the
    right, and the x position (relative to the box) to draw that slice at so
    it lines up exactly where the full string would have been.

    Only asking PIL to draw the handful of on-screen characters - instead of
    the whole (possibly very long) file name at a large negative x every
    frame - is what keeps marquee-scrolling a long name from stuttering.
    """
    if char_width <= 0:
        return text, 2 - offset

    start = max(0, int(offset // char_width))
    visible_chars = int(box_width // char_width) + 3  # slack for partially-visible edge chars
    end = min(len(text), start + visible_chars)

    draw_x = 2 + start * char_width - offset
    return text[start:end], draw_x


def draw_clipped_text(base_image, box, text, font, fill, bg, x=2):
    """
    Draw text clipped to a rectangular box, at horizontal position `x`
    within the box.

    Args:
        base_image: PIL Image to paste onto
        box: (x0, y0, x1, y1) clipping rectangle, also filled with `bg`
        text: string to draw (should already be trimmed to what's visible)
        font: PIL ImageFont
        fill: text color
        bg: background color for the box
        x: horizontal position, in pixels from the box's left edge, to draw text's left edge at
    """
    x0, y0, x1, y1 = box
    layer = Image.new("RGB", (x1 - x0, y1 - y0), bg)
    layer_draw = ImageDraw.Draw(layer)
    layer_draw.text((x, 1), text, fill=fill, font=font)
    base_image.paste(layer, (x0, y0))
