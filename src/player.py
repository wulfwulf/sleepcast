"""
Audio player using mpv.
"""

import time
from pathlib import Path

import mpv


def _mpv_log_handler(level, component, message):
    """Print mpv's own warnings/errors (e.g. audio output failures, decoder
    errors) so they end up in the journal. Called on mpv's event thread."""
    print(f"[mpv] {level} {component}: {message.strip()}")


def _create_mpv():
    player = mpv.MPV(log_handler=_mpv_log_handler, loglevel="warn")
    player.volume = 50  # Volume in range 0-100
    return player


class AudioPlayer:
    """Wrapper around mpv for audio playback."""
    
    # Skip/seek amounts in seconds
    SKIP_NORMAL = 60
    SKIP_FAST = 5 * 60
    # Pressing left/right FAST_PRESS_COUNT times within FAST_PRESS_WINDOW
    # seconds switches to SKIP_FAST steps, which stay active until neither
    # direction has been pressed for FAST_IDLE_TIMEOUT seconds.
    FAST_PRESS_COUNT = 4
    FAST_PRESS_WINDOW = 3.0
    FAST_IDLE_TIMEOUT = 2.0
    
    def __init__(self):
        """Initialize the mpv player."""
        self.player = _create_mpv()
        self.current_file = None
        self.is_paused = True
        self.last_duration = 0.0  # Track previous duration to detect finish
        self._skip_presses = []  # Monotonic timestamps of recent skip presses
        self._fast_skip = False
    
    def load_file(self, file_path):
        """
        Load an audio file for playback.
        
        Args:
            file_path: Path to audio file
        """
        file_path = Path(file_path)
        if not file_path.exists():
            raise FileNotFoundError(f"File not found: {file_path}")
        
        # Reinitialize player if it was terminated
        try:
            if self.player is None:
                self.player = _create_mpv()
            else:
                # Test if player is still alive
                _ = self.player.volume
        except:
            # Player is dead, create a new one
            self.player = _create_mpv()
        
        self.player.play(str(file_path))
        self.player.pause = True
        self.current_file = file_path
        self.is_paused = True
        self.last_duration = 0.0  # Reset on new file load
        
        # Wait for duration to load
        for _ in range(50):  # Try for up to 5 seconds
            try:
                if self.player.duration and self.player.duration > 0:
                    self.last_duration = self.player.duration
                    break
            except:
                pass
            time.sleep(0.1)
    
    def play(self):
        """Start playback."""
        if self.player:
            self.player.pause = False
            self.is_paused = False
    
    def pause(self):
        """Pause playback."""
        if self.player:
            self.player.pause = True
            self.is_paused = True
    
    def toggle_pause(self):
        """Toggle between play and pause."""
        if self.is_paused:
            self.play()
        else:
            self.pause()
    
    def _next_skip_amount(self):
        """Register a skip press and return how many seconds it should move."""
        now = time.monotonic()
        if self._skip_presses and now - self._skip_presses[-1] > self.FAST_IDLE_TIMEOUT:
            self._fast_skip = False
        self._skip_presses = [t for t in self._skip_presses if now - t <= self.FAST_PRESS_WINDOW]
        self._skip_presses.append(now)
        if not self._fast_skip and len(self._skip_presses) >= self.FAST_PRESS_COUNT:
            self._fast_skip = True
            print(f"[player] fast skip on ({self.SKIP_FAST}s steps)")
        return self.SKIP_FAST if self._fast_skip else self.SKIP_NORMAL

    def skip_forward(self):
        """Skip forward by SKIP_NORMAL seconds (SKIP_FAST when pressed rapidly)."""
        amount = self._next_skip_amount()
        if self.player and not self.is_playback_finished():
            try:
                current_pos = self.get_current_position()
                self.player.seek(current_pos + amount, reference="absolute")
            except:
                pass
    
    def skip_backward(self):
        """Skip backward by SKIP_NORMAL seconds (SKIP_FAST when pressed rapidly)."""
        amount = self._next_skip_amount()
        if self.player and not self.is_playback_finished():
            try:
                current_pos = self.get_current_position()
                # Don't go below 0
                new_pos = max(0, current_pos - amount)
                self.player.seek(new_pos, reference="absolute")
            except:
                pass
    
    def set_volume(self, volume):
        """
        Set volume level.
        
        Args:
            volume: Volume level 0-100
        """
        if self.player:
            volume = max(0, min(100, volume))  # Clamp to 0-100
            self.player.volume = volume
    
    def get_volume(self):
        """Get current volume level (0-100)."""
        if self.player:
            return int(self.player.volume)
        return 100
    
    def get_current_position(self):
        """Get current playback position in seconds."""
        if self.player:
            try:
                pos = self.player.time_pos
                return pos if pos is not None else 0.0
            except:
                return 0.0
        return 0.0
    
    def get_duration(self):
        """Get total duration of current file in seconds."""
        if self.player:
            try:
                duration = self.player.duration
                return duration if duration is not None else 0.0
            except:
                return 0.0
        return 0.0
    
    def is_playback_finished(self):
        """Check if playback has finished."""
        if self.player and self.current_file:
            try:
                current_pos = self.get_current_position()
                duration = self.get_duration()
                
                # If duration just dropped to 0 from non-zero, file finished
                if self.last_duration > 0 and duration == 0:
                    self.last_duration = duration
                    return True
                
                # Also check if we're at the end with valid duration
                if duration > 0 and current_pos >= duration - 0.5:
                    self.last_duration = duration
                    return True
                
                # Update last_duration for next check
                if duration > 0:
                    self.last_duration = duration
                    
            except:
                pass
        return False

    def stop(self):
        """Stop playback and shut the mpv instance down. Safe to call again
        afterwards (no-op); load_file creates a fresh instance."""
        if self.player:
            self.player.terminate()
            self.player = None
        self.last_duration = 0.0
