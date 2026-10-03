"""
File browser logic for navigating folders and files.
"""

from pathlib import Path
from dataclasses import dataclass


@dataclass
class MenuItem:
    """Represents a file or folder in the browser."""
    name: str
    path: Path
    is_folder: bool
    
    def __str__(self):
        return f"[{self.name}]" if self.is_folder else self.name


class FileBrowser:
    """Manages file system navigation and state."""
    
    def __init__(self, root_path=None):
        """
        Initialize file browser.
        
        Args:
            root_path: Root directory to browse. Defaults to ~/Music
        """
        if root_path is None:
            root_path = Path.home() / "Music"
        
        self.root_path = Path(root_path)
        self.current_path = self.root_path
        self.selected_index = 0
        self.window_start = 0  # first visible item when the list overflows, see menu_renderer.py
        self.items = []
        self.refresh()
    
    def refresh(self):
        """Reload items from current directory."""
        self.items = []
        self.selected_index = 0
        self.window_start = 0
        
        if self.current_path.exists() and self.current_path.is_dir():
            try:
                entries = sorted(self.current_path.iterdir())
                
                for entry in entries:
                    # Skip hidden files and system files
                    if entry.name.startswith('.'):
                        continue
                    
                    if entry.is_dir():
                        self.items.append(MenuItem(
                            name=entry.name,
                            path=entry,
                            is_folder=True
                        ))
                    elif entry.is_file() and entry.suffix.lower() in {'.mp3', '.m4a', '.flac', '.wav'}:
                        self.items.append(MenuItem(
                            name=entry.stem,  # filename without extension
                            path=entry,
                            is_folder=False
                        ))
            except PermissionError:
                pass
    
    def get_current_items(self):
        """Get current directory items."""
        return self.items
    
    def get_selected_item(self):
        """Get currently selected item, or None if directory is empty."""
        if 0 <= self.selected_index < len(self.items):
            return self.items[self.selected_index]
        return None
    
    def move_up(self):
        """Move selection up."""
        if self.items:
            self.selected_index = (self.selected_index - 1) % len(self.items)
    
    def move_down(self):
        """Move selection down."""
        if self.items:
            self.selected_index = (self.selected_index + 1) % len(self.items)
    
    def select(self):
        """Enter selected folder or select file. Returns the selected item."""
        item = self.get_selected_item()
        if item and item.is_folder:
            self.current_path = item.path
            self.refresh()
            return item
        return item
    
    def back(self):
        """Go back to parent directory."""
        if self.current_path != self.root_path:
            self.current_path = self.current_path.parent
            if self.current_path.parent != self.current_path:  # Not at filesystem root
                self.refresh()
                return True
        return False
    
    def get_breadcrumb(self):
        """Get current path relative to root for display."""
        try:
            relative = self.current_path.relative_to(self.root_path)
            if str(relative) == '.':
                return "/"
            return str(relative)
        except ValueError:
            return str(self.current_path)
