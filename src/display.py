"""
Display driver for GamePi13 LCD screen.
"""

import mmap
import numpy as np
from PIL import Image


class Display:
    """Hardware display driver for GamePi13."""
    
    WIDTH = 240
    HEIGHT = 240
    FRAMEBUFFER = "/dev/fb1"
    
    def __init__(self, framebuffer=FRAMEBUFFER):
        self.width = self.WIDTH
        self.height = self.HEIGHT
        self.size = self.width * self.height * 2
        
        self.file = open(framebuffer, "r+b")
        self.buffer = mmap.mmap(self.file.fileno(), self.size)
    
    def show(self, image):
        """Display a Pillow RGB image on the GamePi13 (RGB888 -> RGB565)."""
        if image.size != (self.width, self.height):
            image = image.resize((self.width, self.height))
        
        rgb = np.asarray(image, dtype=np.uint8)
        r = rgb[:, :, 0].astype(np.uint16)
        g = rgb[:, :, 1].astype(np.uint16)
        b = rgb[:, :, 2].astype(np.uint16)
        
        rgb565 = (((r >> 3) << 11) | ((g >> 2) << 5) | (b >> 3))
        data = rgb565.astype("<u2").tobytes()
        
        self.buffer.seek(0)
        self.buffer.write(data)
        self.buffer.flush()
    
    def clear(self):
        """Clear the display to black."""
        image = Image.new("RGB", (self.width, self.height), "black")
        self.show(image)
    
    def close(self):
        """Close the framebuffer."""
        self.buffer.close()
        self.file.close()
