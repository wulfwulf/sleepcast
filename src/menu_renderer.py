"""
UI rendering for the file browser.
"""

from PIL import Image, ImageDraw, ImageFont
from pathlib import Path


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
        
        # Header with breadcrumb
        breadcrumb = file_browser.get_breadcrumb()
        draw.text((self.PADDING, self.PADDING), f"{breadcrumb}", fill=self.COLOR_TEXT, font=self.font)
        
        # Divider line
        y = self.PADDING + self.LINE_HEIGHT + 2
        draw.line([(self.PADDING, y), (self.WIDTH - self.PADDING, y)], fill=self.COLOR_DIVIDER)
        
        # Items list
        y = y + 5
        items = file_browser.get_current_items()
        selected_idx = file_browser.selected_index
        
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
                
                if actual_idx == selected_idx:
                    # Highlight selected item
                    draw.rectangle(
                        [(self.PADDING - 2, y - 1), (self.WIDTH - self.PADDING + 2, y + self.LINE_HEIGHT - 2)],
                        fill=self.COLOR_HIGHLIGHT_BG
                    )
                    text_color = self.COLOR_HIGHLIGHT_TEXT
                else:
                    text_color = self.COLOR_TEXT
                
                # Draw item
                prefix = "[D] " if item.is_folder else "[F] "
                draw.text((self.PADDING, y), prefix + item.name, fill=text_color, font=self.font)
                y += self.LINE_HEIGHT
        
        # Footer with instructions
        y = self.HEIGHT - self.LINE_HEIGHT - self.PADDING
        draw.line([(self.PADDING, y - 2), (self.WIDTH - self.PADDING, y - 2)], fill=self.COLOR_DIVIDER)
        draw.text((self.PADDING, y + 2), "UP/DN Select  A Enter  B Back", fill=self.COLOR_TEXT, font=self.font)
        
        return image
