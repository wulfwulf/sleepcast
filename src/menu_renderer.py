"""
UI rendering for the file browser and playback menu.
"""

from PIL import Image, ImageDraw, ImageFont
from pathlib import Path
import time

from scroll_text import ScrollState, draw_clipped_text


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
        self.scroll_state = ScrollState()

    def needs_scroll_redraw(self, file_browser):
        """Whether the currently selected item's text overflows and needs animated scrolling."""
        item = file_browser.get_selected_item()
        if not item:
            return False
        text = self._item_text(item)
        available_width = self.WIDTH - 2 * self.PADDING
        return self.font.getlength(text) > available_width

    def _item_text(self, item):
        prefix = "[D] " if item.is_folder else "[F] "
        return prefix + item.name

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
        # fit, anchored so the end of the path stays visible (start clips off-screen)
        breadcrumb = file_browser.get_breadcrumb()
        breadcrumb_width = self.font.getlength(breadcrumb)
        available_width = self.WIDTH - 2 * self.PADDING
        if breadcrumb_width <= available_width:
            breadcrumb_x = self.PADDING
        else:
            breadcrumb_x = self.WIDTH - self.PADDING - breadcrumb_width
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

            # Adjust scroll to keep selected item in view
            scroll_start = max(0, selected_idx - max_visible + 1)

            for i, item in enumerate(items[scroll_start:scroll_start + max_visible]):
                actual_idx = scroll_start + i
                text = self._item_text(item)

                if actual_idx == selected_idx:
                    # Highlight selected item, scrolling its text if it overflows
                    box = (self.PADDING - 2, y - 1, self.WIDTH - self.PADDING + 2, y + self.LINE_HEIGHT - 2)
                    max_offset = max(0, self.font.getlength(text) - available_width)
                    offset = self.scroll_state.get_offset(str(item.path), max_offset)
                    draw_clipped_text(image, box, text, self.font, self.COLOR_HIGHLIGHT_TEXT, self.COLOR_HIGHLIGHT_BG, offset)
                else:
                    draw.text((self.PADDING, y), text, fill=self.COLOR_TEXT, font=self.font)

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
        self.scroll_state = ScrollState()

    def needs_scroll_redraw(self, menu):
        """Whether the currently selected option's text overflows and needs animated scrolling."""
        option = menu.get_selected()
        if not option:
            return False
        available_width = self.WIDTH - 2 * self.PADDING
        return self.font.getlength(option.label) > available_width

    def render(self, title, menu):
        """
        Render a menu's current state to an image.

        Args:
            title: Header text to display
            menu: SimpleMenu instance

        Returns:
            PIL Image
        """
        image = Image.new("RGB", (self.WIDTH, self.HEIGHT), self.COLOR_BG)
        draw = ImageDraw.Draw(image)

        # Header
        draw.text((self.PADDING, self.PADDING), title, fill=self.COLOR_TEXT, font=self.font)

        # Divider line
        y = self.PADDING + self.LINE_HEIGHT + 2
        draw.line([(self.PADDING, y), (self.WIDTH - self.PADDING, y)], fill=self.COLOR_DIVIDER)

        # Options list
        y = y + 5
        options = menu.get_options()
        selected_idx = menu.selected_index
        available_width = self.WIDTH - 2 * self.PADDING

        if not options:
            draw.text((self.PADDING, y), "(no options)", fill=self.COLOR_TEXT, font=self.font)
        else:
            for i, option in enumerate(options):
                if i == selected_idx:
                    # Highlight selected option, scrolling its text if it overflows
                    box = (self.PADDING - 2, y - 1, self.WIDTH - self.PADDING + 2, y + self.LINE_HEIGHT - 2)
                    max_offset = max(0, self.font.getlength(option.label) - available_width)
                    offset = self.scroll_state.get_offset(option.value, max_offset)
                    draw_clipped_text(image, box, option.label, self.font, self.COLOR_HIGHLIGHT_TEXT, self.COLOR_HIGHLIGHT_BG, offset)
                else:
                    draw.text((self.PADDING, y), option.label, fill=self.COLOR_TEXT, font=self.font)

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
        
        # File name at top
        file_name = player.current_file.stem if player.current_file else "No file"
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
