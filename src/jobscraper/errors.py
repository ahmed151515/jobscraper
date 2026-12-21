"""Shared application exceptions that do not require optional native imports."""


class WhatsAppError(RuntimeError):
    """The WhatsApp session is missing, expired, or disconnected."""


class FetchLocked(RuntimeError):
    """The WhatsApp session is busy with auth, channels, or another fetch."""


class SourceError(RuntimeError):
    """An external job Source request failed or returned an unexpected response."""
