"""Built-in local agent CLI classification presets."""

from __future__ import annotations

from ..ai import register_backend

_REGISTERED = False


def register_presets() -> None:
    """Register all built-in CLI classifier presets (idempotent)."""
    global _REGISTERED
    if _REGISTERED:
        return
    from .agy import AgyCLIClient, resolve_agy_binary
    from .claude import ClaudeCLIClient, resolve_claude_binary
    from .codex import CodexCLIClient, resolve_codex_binary
    from .opencode import OpenCodeCLIClient, resolve_opencode_binary

    register_backend("claude", ClaudeCLIClient, resolver=resolve_claude_binary)
    register_backend("codex", CodexCLIClient, resolver=resolve_codex_binary)
    register_backend("opencode", OpenCodeCLIClient, resolver=resolve_opencode_binary)
    register_backend("agy", AgyCLIClient, resolver=resolve_agy_binary)
    _REGISTERED = True
