#!/usr/bin/env python3
"""
Simple test script to debug mpv library.
"""

import time
from pathlib import Path

print("Attempting to import mpv...")
try:
    import mpv
    print("mpv imported successfully")
except ImportError as e:
    print(f"Failed to import mpv: {e}")
    exit(1)

print("Creating mpv player...")
try:
    player = mpv.MPV()
    print("mpv player created successfully")
except Exception as e:
    print(f"Failed to create player: {e}")
    exit(1)

# Test file
test_file = Path(__file__).parent / "library" / "test.mp3"
print(f"Test file path: {test_file}")
print(f"Test file exists: {test_file.exists()}")

if not test_file.exists():
    print(f"ERROR: Test file not found at {test_file}")
    exit(1)

print("Loading and playing file...")
try:
    player.play(str(test_file))
    print("File loaded and playing")
    print("Sleeping for 5 seconds...")
    time.sleep(5)
    print("Stopping playback...")
    player.terminate()
    print("Test complete!")
except Exception as e:
    print(f"Error during playback: {e}")
    exit(1)
