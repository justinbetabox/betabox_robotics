class AudioError(Exception):
    """Base exception for audio operations."""


class SpeechError(AudioError):
    """Raised when speech synthesis fails."""


class PlaybackError(AudioError):
    """Raised when audio playback fails."""


class AmplifierError(AudioError):
    """Raised when amplifier control fails."""


class PlaybackCancelled(PlaybackError):
    """Raised when an audio playback operation is cancelled."""


class PlaybackBusy(PlaybackError):
    """Raised when another audio operation is active."""


class PlaybackOwnershipError(PlaybackError):
    """Raised when an account cannot control active playback."""


class AudioClientError(AudioError):
    """Raised when communication with the Audio service fails."""
