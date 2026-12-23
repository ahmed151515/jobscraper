# 06: Desktop Sources — WhatsApp Channels + QR modal and Wuzzuf multi-selects

**What to build:** Build the **Sources & Schedule** screen's **WhatsApp Channels** tab (fetch-only status, secondary-number warning, channel search/bulk toggle/sync, live QR link modal, `Not linked`/`Logged out` recovery) and **Wuzzuf** tab (all seven structured pre-filters using real searchable multi-select dropdowns driven by `wuzzuf_filter_options()`, `No limit` experience toggle, float delay, and **Re-scan Recent Jobs** cursor reset).

**Blocked by:** 01, 02, 03, 04

**Status:** ready-for-agent

- [ ] WhatsApp tab clearly states **fetch-only mode** (no persistent listener or fake live heartbeat), displays the secondary-number warning, and shows the last fetch timestamp.
- [ ] Channel table displays `Enabled` checkbox, `Channel Name`, `JID`, `Channel cursor`, Post count, and colored status/error (`OK`, error string, `Disabled`), with search filter, **Enable All** / **Disable All**, and background **Sync Followed Channels** action honoring `whatsapp.lock`.
- [ ] `Not linked` and `Logged out` states render clear recovery CTAs opening `QRLinkDialog`.
- [ ] `QRLinkDialog` runs `WhatsAppSession(..., allow_qr=True, qr_callback=...)` inside a worker thread, renders crisp QR codes via `segno`, displays expiry/timeout countdown and **Refresh QR**, and closes cleanly without hanging threads if cancelled or closed early.
- [ ] Wuzzuf tab exposes `Enabled`, `max_new_per_run`, `page_size`, floating-point `request_delay_seconds` (`QDoubleSpinBox`), and all seven pre-filters dynamically built from `wuzzuf_filter_options(observed=...)`:
  - `countries`, `cities`, `career_levels`, `work_types`, `work_roles` allow custom values.
  - `work_modes` enforces `allow_custom=False` (strict `On-site`, `Hybrid`, `Remote`).
  - `max_experience_years` provides a `No limit` checkbox distinct from `0`.
- [ ] Saving Wuzzuf settings validates and writes atomically to `config.json` without losing unrelated config keys.
- [ ] **Re-scan Recent Jobs** asks for confirmation explaining cursor reset (capped by `MAX_PAGES × page_size`) and clears Wuzzuf's cursor via the DB helper.
- [ ] Offscreen Qt tests verify WhatsApp search/bulk toggle, QR dialog rendering/cancellation with a fake session factory, Wuzzuf dropdown wiring (`work_modes` strictness + `No limit` vs `0` + float delay), config round-trip save, and cursor reset confirmation.
