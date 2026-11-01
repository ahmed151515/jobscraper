# Keep every Source Channel for a Post

**Status:** Accepted (updated 2026-10-28)

Posts are deduplicated by a hash of their normalized text. The original plan stored only the first Channel that carried a Post, so a job cross-posted to several Channels lost the other Sources. We store Posts in `posts` and Post-Channel links in `post_channels`, so a duplicate hash adds a Source instead of creating a new Post; the UI shows every Source Channel.

Normalization for the hash is Unicode NFKC, case folding, whitespace collapse, and basic Arabic normalization. The raw text is stored separately for display.

**Consequences:** the UI joins through `post_channels`; `js status` reports per-Channel progress from `channels`; disabling one Channel does not remove a Post that another Channel still carries; the hash remains the identity of a Post.
