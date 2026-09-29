"""
Audio player using mpv.
"""

import logging
import mpv
from pathlib import Path

log = logging.getLogger("player")
mpv_log = logging.getLogger("mpv")

_MPV_LOG_LEVELS = {
    "fatal": logging.CRITICAL,
    "error": logging.ERROR,
    "warn": logging.WARNING,
}


def _mpv_log_handler(level, component, message):
    """Forward mpv's own warnings/errors (audio output failures, underruns,
    decoder errors) into the app log. Called on mpv's event thread."""
    mpv_log.log(_MPV_LOG_LEVELS.get(level, logging.INFO), f"{component}: {message.strip()}")


def _create_mpv():
    player = mpv.MPV(log_handler=_mpv_log_handler, loglevel="warn")
    player.volume = 50  # Volume in range 0-100
    return player


class AudioPlayer:
    """Wrapper around mpv for audio playback."""
    
    # Skip/seek amounts in seconds
    SKIP_FORWARD = 15
    SKIP_BACKWARD = 15
    
    def __init__(self):
        """Initialize the mpv player."""
        self.player = _create_mpv()
        self.current_file = None
        self.is_paused = True
        self.last_duration = 0.0  # Track previous duration to detect finish
    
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
        import time
        for _ in range(50):  # Try for up to 5 seconds
            try:
                if self.player.duration and self.player.duration > 0:
                    self.last_duration = self.player.duration
                    break
            except:
                pass
            time.sleep(0.1)
        else:
            log.warning(f"duration not available after 5s for {file_path.name}")
        log.info(f"loaded {file_path.name} (duration {self.last_duration:.0f}s)")
    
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
    
    def skip_forward(self):
        """Skip forward by SKIP_FORWARD seconds."""
        if self.player and not self.is_playback_finished():
            try:
                current_pos = self.get_current_position()
                self.player.seek(current_pos + self.SKIP_FORWARD, reference="absolute")
            except:
                pass
    
    def skip_backward(self):
        """Skip backward by SKIP_BACKWARD seconds."""
        if self.player and not self.is_playback_finished():
            try:
                current_pos = self.get_current_position()
                # Don't go below 0
                new_pos = max(0, current_pos - self.SKIP_BACKWARD)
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
        """Stop playback and unload file."""
        if self.player:
            self.player.terminate()
        self.last_duration = 0.0
    
    def close(self):
        """Close the player and clean up resources."""
        try:
            self.player.terminate()
        except:
            pass
