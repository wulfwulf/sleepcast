"""
Audio player using mpv.
"""

import mpv
from pathlib import Path


class AudioPlayer:
    """Wrapper around mpv for audio playback."""
    
    # Skip/seek amounts in seconds
    SKIP_FORWARD = 15
    SKIP_BACKWARD = 15
    
    def __init__(self):
        """Initialize the mpv player."""
        self.player = mpv.MPV()
        self.current_file = None
        self.is_paused = True
        
        # Volume in range 0-100
        self.player.volume = 50
    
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
                self.player = mpv.MPV()
                self.player.volume = 50
            else:
                # Test if player is still alive
                _ = self.player.volume
        except:
            # Player is dead, create a new one
            self.player = mpv.MPV()
            self.player.volume = 50
        
        self.player.play(str(file_path))
        self.player.pause = True
        self.current_file = file_path
        self.is_paused = True
        
        # Wait for duration to load
        import time
        for _ in range(50):  # Try for up to 5 seconds
            try:
                if self.player.duration and self.player.duration > 0:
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
        """Check if playback has finished (position >= duration)."""
        if self.player and self.current_file:
            try:
                current_pos = self.get_current_position()
                duration = self.get_duration()
                # Consider finished if we're at or very close to the end
                return duration > 0 and current_pos >= duration - 0.5
            except:
                return False
        return False
    
    def restart(self):
        """Restart the current file from the beginning (paused)."""
        if self.current_file and self.player:
            try:
                # Always try to reload the file completely for a clean restart
                file_path = self.current_file
                self.player.play(str(file_path))
                self.player.pause = True
                self.is_paused = True
                print(f"[Player] Restarted: {file_path.name}")
            except Exception as e:
                print(f"[Player] Error restarting: {e}")
                pass
    
    def stop(self):
        """Stop playback and unload file."""
        if self.player:
            self.player.terminate()
    
    def close(self):
        """Close the player and clean up resources."""
        try:
            self.player.terminate()
        except:
            pass
