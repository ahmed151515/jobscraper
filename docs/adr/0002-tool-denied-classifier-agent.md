# Run the Classifier in a tool-denied opencode agent

**Status:** Superseded by ADR 0006 (2026-10-28). This ADR records the earlier opencode design. V1 uses an OpenAI-compatible HTTP client with no tools.

Channel Posts are untrusted text, and opencode plan mode can read files; during the initial test it read `.bash_history`. The Classifier therefore uses a bundled `ws-classifier` primary agent with every tool permission denied, temperature 0, and one step, spawned from an empty sandbox with the prompt on stdin and `OPENCODE_CONFIG_DIR` pointing at the bundled config. It runs as a dedicated OS user; a future hardening step can split it into a second user without access to `auth_info/`.

**Consequences:** the Classifier cannot read `auth_info/` or personal files through tools even if a Post injects instructions; the agent definition must be shipped and refreshed by `ws`; a Post can still influence the Model's output for its batch, so false rejections remain possible.
