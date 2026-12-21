# Keep every Source for a Post

**Status:** Accepted (updated 2026-12-21)

Posts collected from WhatsApp Channels are deduplicated by a SHA-256 hash of their normalized text. The original plan stored only the first Channel that carried a Post, so a job cross-posted to several Channels lost the other Sources. We store Posts in `posts` and Post-Source links in `post_channels` (generalized to cover any Source as external Sources are added), so a duplicate hash adds a Source instead of creating a new Post; the UI shows every Source.

Normalization for the hash is Unicode NFKC, case folding, whitespace collapse, and basic Arabic normalization. The raw text is stored separately for display.

**Multi-source update (2026-12-21):** External job Sources (such as Wuzzuf) deduplicate within themselves by `(source_key, external_id)` so repeated fetches skip already-seen listings before fetching details or classifying, even if listing text changes slightly. We deliberately do **not** add cross-source fuzzy or canonical-URL deduplication between Wuzzuf and WhatsApp: real instance data (`2,850` posts) showed only `14` Wuzzuf links (`0.5%`), so the extra complexity is not justified. Exact identical normalized text hashes remain handled automatically with no extra machinery.

**Consequences:** the UI joins through the Post-Source link table; `js status` reports per-Source progress; disabling one Source does not remove a Post that another Source still carries; WhatsApp Posts remain keyed by normalized text hash while external Sources skip duplicates by `(source_key, external_id)`.
