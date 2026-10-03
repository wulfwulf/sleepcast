"""
UI rendering for the file browser and playback menu.
"""

from PIL import Image, ImageDraw, ImageFont
from pathlib import Path
import math
import time

from scroll_text import ScrollState, draw_clipped_text, text_width, truncate_to_width, visible_window


def _list_window_start(menu, selected_idx, item_count, max_visible):
    """
    First index of the visible slice of a list that's longer than the screen.

    The window only moves when the selection would otherwise leave it: moving
    down past the bottom row shifts it down by one, moving up past the top row
    shifts it up by one, and moving within the visible rows leaves it alone
    (wrapping from first to last item jumps it to the end, and vice versa).
    The position is kept on the menu model (`menu.window_start`) so each list
    remembers its own window independently.
    """
    start = menu.window_start
    if selected_idx < start:
        start = selected_idx
    elif selected_idx >= start + max_visible:
        start = selected_idx - max_visible + 1
    # Clamp, e.g. when a Bluetooth device list shrinks during a scan
    start = max(0, min(start, item_count - max_visible))
    menu.window_start = start
    return start


class FileBrowserUI:
    """Renders file browser UI to PIL images."""
    
    WIDTH = 240
    HEIGHT = 240
    LINE_HEIGHT = 36
    PADDING = 10
    
    # Color palette
    COLOR_BG = "#2D132B"
    COLOR_TEXT = "#7F1437"
    COLOR_HIGHLIGHT_BG = "#7F1437"
    COLOR_HIGHLIGHT_TEXT = "#2D132B"
    COLOR_DIVIDER = "#7F1437"

    def __init__(self):
        # Load JetBrains Mono font
        font_path = Path(__file__).parent.parent / "assets" / "fonts" / "JetBrainsMono" / "JetBrainsMono-Regular.ttf"
        self.font = ImageFont.truetype(str(font_path), size=20)
        self.char_width = self.font.getlength("0")  # monospace font, see scroll_text.py
        self.scroll_state = ScrollState()

    def needs_scroll_redraw(self, file_browser):
        """Whether the currently selected item's text overflows and needs animated scrolling."""
        item = file_browser.get_selected_item()
        if not item:
            return False
        text = self._item_text(item)
        available_width = self.WIDTH - 2 * self.PADDING
        return text_width(text, self.char_width) > available_width

    def _item_text(self, item):
        # Leading chevron marks folders (the Finder/VS Code disclosure-arrow
        # convention) - it has to be at the front, not a trailing marker,
        # since a long file name scrolls for a while before its end is visible.
        return f"› {item.name}" if item.is_folder else item.name

    def render(self, file_browser):
        """
        Render current browser state to an image.

        Args:
            file_browser: FileBrowser instance

        Returns:
            PIL Image
        """
        image = Image.new("RGB", (self.WIDTH, self.HEIGHT), self.COLOR_BG)
        draw = ImageDraw.Draw(image)

        # Header with breadcrumb: left-aligned normally, but if it's too long to
        # fit, anchored so the end of the path stays visible (start clips off-screen).
        # The space on the right is reserved for the battery indicator.
        breadcrumb = file_browser.get_breadcrumb()
        breadcrumb_width = self.font.getlength(breadcrumb)
        header_width = self.WIDTH - 2 * self.PADDING - BatteryIndicatorUI.RESERVED_WIDTH
        if breadcrumb_width <= header_width:
            breadcrumb_x = self.PADDING
        else:
            breadcrumb_x = self.PADDING + header_width - breadcrumb_width
        draw.text((breadcrumb_x, self.PADDING), breadcrumb, fill=self.COLOR_TEXT, font=self.font)

        # Divider line
        y = self.PADDING + self.LINE_HEIGHT + 2
        draw.line([(self.PADDING, y), (self.WIDTH - self.PADDING, y)], fill=self.COLOR_DIVIDER)

        # Items list
        y = y + 5
        items = file_browser.get_current_items()
        selected_idx = file_browser.selected_index
        available_width = self.WIDTH - 2 * self.PADDING

        if not items:
            draw.text((self.PADDING, y), "(empty folder)", fill=self.COLOR_TEXT, font=self.font)
        else:
            # Calculate how many items we can show
            available_height = self.HEIGHT - y - self.PADDING
            max_visible = available_height // self.LINE_HEIGHT

            # Only scroll the list when the selection leaves the visible window
            scroll_start = _list_window_start(file_browser, selected_idx, len(items), max_visible)

            for i, item in enumerate(items[scroll_start:scroll_start + max_visible]):
                actual_idx = scroll_start + i
                text = self._item_text(item)

                if actual_idx == selected_idx:
                    # Highlight selected item, scrolling its text if it overflows
                    box = (self.PADDING - 2, y - 1, self.WIDTH - self.PADDING + 2, y + self.LINE_HEIGHT - 2)
                    max_offset = max(0, text_width(text, self.char_width) - available_width)
                    offset = self.scroll_state.get_offset(str(item.path), max_offset)
                    visible_text, draw_x = visible_window(text, self.char_width, offset, available_width)
                    draw_clipped_text(image, box, visible_text, self.font, self.COLOR_HIGHLIGHT_TEXT, self.COLOR_HIGHLIGHT_BG, draw_x)
                else:
                    display_text = truncate_to_width(text, self.char_width, available_width)
                    draw.text((self.PADDING, y), display_text, fill=self.COLOR_TEXT, font=self.font)

                y += self.LINE_HEIGHT

        return image


class SimpleMenuUI:
    """Renders a simple list-based menu (e.g. main menu, Bluetooth menu) to PIL images."""

    WIDTH = 240
    HEIGHT = 240
    LINE_HEIGHT = 36
    PADDING = 10

    # Color palette
    COLOR_BG = "#2D132B"
    COLOR_TEXT = "#7F1437"
    COLOR_HIGHLIGHT_BG = "#7F1437"
    COLOR_HIGHLIGHT_TEXT = "#2D132B"
    COLOR_DIVIDER = "#7F1437"

    def __init__(self):
        # Load JetBrains Mono font
        font_path = Path(__file__).parent.parent / "assets" / "fonts" / "JetBrainsMono" / "JetBrainsMono-Regular.ttf"
        self.font = ImageFont.truetype(str(font_path), size=20)
        self.char_width = self.font.getlength("0")  # monospace font, see scroll_text.py
        self.scroll_state = ScrollState()

    def needs_scroll_redraw(self, menu):
        """Whether the currently selected option's text overflows and needs animated scrolling."""
        option = menu.get_selected()
        if not option:
            return False
        available_width = self.WIDTH - 2 * self.PADDING
        return text_width(self._option_text(option), self.char_width) > available_width

    def _option_text(self, option):
        # See FileBrowserUI._item_text: same leading-chevron convention for
        # options that navigate to another menu (e.g. Files, Bluetooth,
        # Pair New Device) vs. leaf entries (e.g. a specific device).
        return f"› {option.label}" if option.is_folder else option.label

    def render(self, title, menu, empty_text="(no options)"):
        """
        Render a menu's current state to an image.

        Args:
            title: Header text to display
            menu: SimpleMenu instance
            empty_text: Text to show when the menu has no options

        Returns:
            PIL Image
        """
        image = Image.new("RGB", (self.WIDTH, self.HEIGHT), self.COLOR_BG)
        draw = ImageDraw.Draw(image)

        # Header, leaving room on the right for the battery indicator
        header_width = self.WIDTH - 2 * self.PADDING - BatteryIndicatorUI.RESERVED_WIDTH
        header_text = truncate_to_width(title, self.char_width, header_width)
        draw.text((self.PADDING, self.PADDING), header_text, fill=self.COLOR_TEXT, font=self.font)

        # Divider line
        y = self.PADDING + self.LINE_HEIGHT + 2
        draw.line([(self.PADDING, y), (self.WIDTH - self.PADDING, y)], fill=self.COLOR_DIVIDER)

        # Options list
        y = y + 5
        options = menu.get_options()
        selected_idx = menu.selected_index
        available_width = self.WIDTH - 2 * self.PADDING

        if not options:
            draw.text((self.PADDING, y), empty_text, fill=self.COLOR_TEXT, font=self.font)
        else:
            available_height = self.HEIGHT - y - self.PADDING
            max_visible = available_height // self.LINE_HEIGHT
            scroll_start = _list_window_start(menu, selected_idx, len(options), max_visible)

            for i, option in enumerate(options[scroll_start:scroll_start + max_visible], start=scroll_start):
                text = self._option_text(option)

                if i == selected_idx:
                    # Highlight selected option, scrolling its text if it overflows
                    box = (self.PADDING - 2, y - 1, self.WIDTH - self.PADDING + 2, y + self.LINE_HEIGHT - 2)
                    max_offset = max(0, text_width(text, self.char_width) - available_width)
                    offset = self.scroll_state.get_offset(option.value, max_offset)
                    visible_text, draw_x = visible_window(text, self.char_width, offset, available_width)
                    draw_clipped_text(image, box, visible_text, self.font, self.COLOR_HIGHLIGHT_TEXT, self.COLOR_HIGHLIGHT_BG, draw_x)
                else:
                    display_text = truncate_to_width(text, self.char_width, available_width)
                    draw.text((self.PADDING, y), display_text, fill=self.COLOR_TEXT, font=self.font)

                y += self.LINE_HEIGHT

        return image


class PlaybackUI:
    """Renders playback menu UI to PIL images."""
    
    WIDTH = 240
    HEIGHT = 240
    PADDING = 10
    
    # Color palette
    COLOR_BG = "#2D132B"
    COLOR_TEXT = "#7F1437"
    COLOR_DIVIDER = "#7F1437"
    COLOR_PROGRESS = "#7F1437"
    COLOR_VOLUME_BG = "#7F1437"
    
    # Volume popup
    VOLUME_POPUP_DURATION = 1.0  # seconds
    VOLUME_POPUP_WIDTH = 120
    VOLUME_POPUP_HEIGHT = 80
    VOLUME_SEGMENTS = 10
    
    def __init__(self):
        # Load JetBrains Mono font
        font_path = Path(__file__).parent.parent / "assets" / "fonts" / "JetBrainsMono" / "JetBrainsMono-Regular.ttf"
        self.font_large = ImageFont.truetype(str(font_path), size=20)
        self.font_small = ImageFont.truetype(str(font_path), size=14)
        self.font_icon = ImageFont.truetype(str(font_path), size=60)  # 3x larger for play/pause
        
        # Volume popup state
        self.volume_popup_time = None
    
    def render(self, player, show_volume=False):
        """
        Render playback menu to an image.
        
        Args:
            player: AudioPlayer instance
            show_volume: Whether to show volume popup
            
        Returns:
            PIL Image
        """
        image = Image.new("RGB", (self.WIDTH, self.HEIGHT), self.COLOR_BG)
        draw = ImageDraw.Draw(image)
        
        # File name at top, leaving room on the right for the battery indicator
        file_name = player.current_file.stem if player.current_file else "No file"
        header_width = self.WIDTH - 2 * self.PADDING - BatteryIndicatorUI.RESERVED_WIDTH
        file_name = truncate_to_width(file_name, self.font_large.getlength("0"), header_width)
        draw.text((self.PADDING, self.PADDING), file_name, fill=self.COLOR_TEXT, font=self.font_large)
        
        # Play/pause icon in center
        center_x = self.WIDTH // 2
        center_y = self.HEIGHT // 2
        self._draw_play_pause_icon(draw, center_x, center_y-20, player.is_paused)
        
        # Progress bar at bottom
        y_progress = self.HEIGHT - 30
        draw.line([(self.PADDING, y_progress), (self.WIDTH - self.PADDING, y_progress)], fill=self.COLOR_DIVIDER)
        
        # Progress bar fill
        current_pos = player.get_current_position()
        duration = player.get_duration()
        
        if duration > 0:
            progress_width = (self.WIDTH - 2 * self.PADDING) * (current_pos / duration)
        else:
            progress_width = 0
        
        if progress_width > 0:
            draw.rectangle(
                [(self.PADDING, y_progress - 2), (self.PADDING + progress_width, y_progress + 2)],
                fill=self.COLOR_PROGRESS
            )
        
        # Time display
        current_min = int(current_pos) // 60
        current_sec = int(current_pos) % 60
        duration_min = int(duration) // 60
        duration_sec = int(duration) % 60
        time_str = f"{current_min}:{current_sec:02d} / {duration_min}:{duration_sec:02d}"
        draw.text((self.PADDING, y_progress + 10), time_str, fill=self.COLOR_TEXT, font=self.font_small)
        
        # Volume popup
        if show_volume:
            self._draw_volume_popup(draw, player.get_volume())
        
        return image
    
    def _draw_play_pause_icon(self, draw, center_x, center_y, is_paused):
        """
        Draw play or pause icon in ASCII art.
        
        Args:
            draw: ImageDraw object
            center_x: X coordinate for center
            center_y: Y coordinate for center
            is_paused: True for pause icon, False for play icon
        """
        if is_paused:
            # Pause icon: two vertical bars
            icon_text = "■"
        else:
            # Play icon: triangle pointing right
            icon_text = "▶︎"
        
        # Get text bbox to center it properly
        bbox = draw.textbbox((0, 0), icon_text, font=self.font_icon)
        text_width = bbox[2] - bbox[0]
        text_height = bbox[3] - bbox[1]
        
        x = center_x - text_width // 2
        y = center_y - text_height // 2
        
        draw.text((x, y), icon_text, fill=self.COLOR_TEXT, font=self.font_icon)
    
    def _draw_volume_popup(self, draw, volume):
        """
        Draw volume control popup.
        
        Args:
            draw: ImageDraw object
            volume: Current volume 0-100
        """
        # Center the popup
        popup_x = (self.WIDTH - self.VOLUME_POPUP_WIDTH) // 2
        popup_y = (self.HEIGHT - self.VOLUME_POPUP_HEIGHT) // 2
        
        # Draw popup background and border
        draw.rectangle(
            [(popup_x, popup_y), (popup_x + self.VOLUME_POPUP_WIDTH, popup_y + self.VOLUME_POPUP_HEIGHT)],
            fill=self.COLOR_BG,
            outline=self.COLOR_VOLUME_BG
        )
        
        # Volume bar with segments
        bar_y = popup_y + self.VOLUME_POPUP_HEIGHT - 25
        bar_x = popup_x + 10
        bar_width = self.VOLUME_POPUP_WIDTH - 20
        segment_width = bar_width // self.VOLUME_SEGMENTS
        gap = 2
        
        active_segments = (volume // 10)
        
        for i in range(self.VOLUME_SEGMENTS):
            seg_x = bar_x + (i * segment_width)
            seg_width = segment_width - gap
            
            if i < active_segments:
                # Filled segment
                draw.rectangle(
                    [(seg_x, bar_y), (seg_x + seg_width, bar_y + 8)],
                    fill=self.COLOR_VOLUME_BG
                )
            else:
                # Empty segment - background fill with border
                draw.rectangle(
                    [(seg_x, bar_y), (seg_x + seg_width, bar_y + 8)],
                    fill=self.COLOR_BG,
                    outline=self.COLOR_VOLUME_BG
                )
        
        # Volume percentage - centered in popup
        volume_text = f"{volume}%"
        bbox = draw.textbbox((0, 0), volume_text, font=self.font_large)
        text_width = bbox[2] - bbox[0]
        text_x = popup_x + (self.VOLUME_POPUP_WIDTH - text_width) // 2
        text_y = popup_y + 15
        draw.text((text_x, text_y), volume_text, fill=self.COLOR_TEXT, font=self.font_large)


class StatusPopupUI:
    """
    Renders the spinner/success/error popup used for Bluetooth pair/connect
    status (e.g. "Pairing with AirPods Pro...", then a success or error
    message) - a centered box over whatever menu is currently on screen,
    styled like the playback menu's volume popup.
    """

    WIDTH = 240
    HEIGHT = 240

    POPUP_WIDTH = 200
    POPUP_HEIGHT = 90

    COLOR_BG = "#2D132B"
    COLOR_TEXT = "#7F1437"
    COLOR_BORDER = "#7F1437"

    SPINNER_FRAMES = ["|", "/", "-", "\\"]
    SPINNER_INTERVAL = 0.15  # seconds per frame

    # Filled/hollow square stand in for a checkmark/cross - JetBrainsMono has
    # no glyph for U+2713/U+2717 (confirmed via the font's cmap table; both
    # fall back to the .notdef box), but does have these, matching the same
    # paired/connected indicator used in the device-list menus (main.py).
    ICONS = {"success": "■", "error": "□"}

    def __init__(self):
        font_path = Path(__file__).parent.parent / "assets" / "fonts" / "JetBrainsMono" / "JetBrainsMono-Regular.ttf"
        self.font = ImageFont.truetype(str(font_path), size=18)
        self.font_icon = ImageFont.truetype(str(font_path), size=28)
        self.scroll_state = ScrollState()

    def render_over(self, base_image, text, phase):
        """
        Draw the popup onto an already-rendered image.

        Args:
            base_image: PIL Image to draw onto (mutated in place)
            text: status text, e.g. "Pairing with AirPods Pro...", "Paired", "Not in range"
            phase: "in_progress" | "success" | "error"

        Returns:
            base_image
        """
        draw = ImageDraw.Draw(base_image)

        popup_x = (self.WIDTH - self.POPUP_WIDTH) // 2
        popup_y = (self.HEIGHT - self.POPUP_HEIGHT) // 2

        draw.rectangle(
            [(popup_x, popup_y), (popup_x + self.POPUP_WIDTH, popup_y + self.POPUP_HEIGHT)],
            fill=self.COLOR_BG,
            outline=self.COLOR_BORDER,
        )

        if phase == "in_progress":
            frame_idx = int(time.time() / self.SPINNER_INTERVAL) % len(self.SPINNER_FRAMES)
            icon_text = self.SPINNER_FRAMES[frame_idx]
        else:
            icon_text = self.ICONS[phase]

        icon_bbox = draw.textbbox((0, 0), icon_text, font=self.font_icon)
        icon_width = icon_bbox[2] - icon_bbox[0]
        icon_y = popup_y + 12
        draw.text((popup_x + (self.POPUP_WIDTH - icon_width) // 2, icon_y), icon_text,
                   fill=self.COLOR_TEXT, font=self.font_icon)

        # Status text, centered if it fits, otherwise clipped and scrolled
        # the same way an overlong list item scrolls (see scroll_text.py).
        inner_padding = 10
        text_y = popup_y + self.POPUP_HEIGHT - 34
        available_width = self.POPUP_WIDTH - 2 * inner_padding
        text_width = self.font.getlength(text)

        if text_width <= available_width:
            centered_x = popup_x + (self.POPUP_WIDTH - text_width) // 2
            draw.text((centered_x, text_y), text, fill=self.COLOR_TEXT, font=self.font)
        else:
            box = (popup_x + inner_padding, text_y, popup_x + self.POPUP_WIDTH - inner_padding, text_y + 24)
            max_offset = text_width - available_width
            offset = self.scroll_state.get_offset(text, max_offset)
            draw_clipped_text(base_image, box, text, self.font, self.COLOR_TEXT, self.COLOR_BG, 2 - offset)

        return base_image


class ToastUI:
    """
    Small transient message shown over the current menu - used for the
    auto-reconnect-to-last-device outcome on startup/wake. Unlike
    StatusPopupUI's modal popup, this shows only the final success/error
    result (no spinner): the connect attempt happens silently in the
    background while the user can keep navigating, and only the outcome
    interrupts them, briefly.
    """

    WIDTH = 240
    HEIGHT = 240
    PADDING = 10

    COLOR_BG = "#2D132B"
    COLOR_TEXT = "#7F1437"
    COLOR_BORDER = "#7F1437"

    def __init__(self):
        font_path = Path(__file__).parent.parent / "assets" / "fonts" / "JetBrainsMono" / "JetBrainsMono-Regular.ttf"
        self.font = ImageFont.truetype(str(font_path), size=14)

    def render_over(self, base_image, text):
        """Draw the toast onto an already-rendered image. Returns base_image."""
        draw = ImageDraw.Draw(base_image)

        max_text_width = self.WIDTH - 2 * self.PADDING - 16
        while self.font.getlength(text) > max_text_width and len(text) > 1:
            text = text[:-4] + "..."

        text_width = self.font.getlength(text)
        box_width = min(self.WIDTH - 2 * self.PADDING, text_width + 16)
        box_height = 26
        box_x = (self.WIDTH - box_width) // 2
        box_y = self.HEIGHT - self.PADDING - box_height

        draw.rectangle(
            [(box_x, box_y), (box_x + box_width, box_y + box_height)],
            fill=self.COLOR_BG,
            outline=self.COLOR_BORDER,
        )
        text_x = box_x + (box_width - text_width) // 2
        draw.text((text_x, box_y + 6), text, fill=self.COLOR_TEXT, font=self.font)

        return base_image


class BatteryIndicatorUI:
    """
    Battery indicator drawn in the top-right corner of every menu's header:
    "[IIII]" with the percentage centered underneath, both at half the
    header font size so the two lines fit in the header's height. Each "I"
    is 25% of charge - filled ones in the text color, empty ones darker.
    """

    WIDTH = 240
    PADDING = 10
    HEADER_HEIGHT = 36  # same as the menus' LINE_HEIGHT

    # Horizontal space headers must leave free on the right for the
    # indicator: "[IIII]" is 6 chars at 6px each (JetBrainsMono's advance
    # is 0.6em, at size 10), plus a small gap to the header text.
    RESERVED_WIDTH = 40

    COLOR_BG = "#2D132B"
    COLOR_TEXT = "#7F1437"
    COLOR_CHARGE = "#7F1437"
    COLOR_EMPTY = "#510A32"

    BARS = 4
    # Text baselines within the header, picked so the two-line block is
    # vertically centered on the 20px header text next to it
    BAR_BASELINE = 11
    PERCENT_BASELINE = 22

    def __init__(self):
        font_path = Path(__file__).parent.parent / "assets" / "fonts" / "JetBrainsMono" / "JetBrainsMono-Regular.ttf"
        self.font = ImageFont.truetype(str(font_path), size=10)
        self.char_width = self.font.getlength("0")
        # The indicator only changes when the percentage does, but menus can
        # redraw at 20 fps while text scrolls - so render it once per value
        # and paste the cached image.
        self._cache_percent = object()
        self._cache_image = None

    def render_over(self, base_image, percent):
        """
        Draw the indicator onto an already-rendered menu image.

        Args:
            base_image: PIL Image to draw onto (mutated in place)
            percent: battery charge 0-100, or None if unknown

        Returns:
            base_image
        """
        if percent != self._cache_percent:
            self._cache_image = self._render(percent)
            self._cache_percent = percent
        x = self.WIDTH - self.PADDING - self._cache_image.width
        base_image.paste(self._cache_image, (x, self.PADDING))
        return base_image

    def _render(self, percent):
        bar_chars = 2 + self.BARS
        width = math.ceil(bar_chars * self.char_width)
        image = Image.new("RGB", (width, self.HEADER_HEIGHT), self.COLOR_BG)
        draw = ImageDraw.Draw(image)

        # A bar stays lit until its whole 25% is used up (1-25% -> one bar)
        filled = 0 if percent is None else math.ceil(percent / (100 / self.BARS))

        draw.text((0, self.BAR_BASELINE), "[", fill=self.COLOR_TEXT, font=self.font, anchor="ls")
        for i in range(self.BARS):
            color = self.COLOR_CHARGE if i < filled else self.COLOR_EMPTY
            draw.text(((i + 1) * self.char_width, self.BAR_BASELINE), "I", fill=color, font=self.font, anchor="ls")
        draw.text(((bar_chars - 1) * self.char_width, self.BAR_BASELINE), "]",
                  fill=self.COLOR_TEXT, font=self.font, anchor="ls")

        percent_text = "--%" if percent is None else f"{percent}%"
        percent_x = (bar_chars - len(percent_text)) * self.char_width / 2
        draw.text((percent_x, self.PERCENT_BASELINE), percent_text, fill=self.COLOR_TEXT, font=self.font, anchor="ls")

        return image
