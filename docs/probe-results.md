# Phase 0 Probe Results

**Status:** PASS, with one open item deferred to Phase 5.

**Date:** 2026-10-28

**OS:** Windows (win32)

**Python:** 3.11.15

**Library:** `neonize==0.5.2`

**Probe:** throwaway `scripts/probe_whatsapp.py`, read-only

**Data directory:** `.probe-data-2` (scratch, excluded from git)

**Test Channel:** `Test`, JID `<redacted>@newsletter`

**Test account:** `<redacted>@s.whatsapp.net`

**Identifiers:** redacted for publication.

**FFmpeg:** not installed. `neonize` warns that media operations are unavailable. Text and caption fetching worked anyway.

## Summary

| Check | Result | Evidence |
| --- | --- | --- |
| Fresh Python 3.11 environment | PASS | `.venv` created with Python 3.11.15 |
| Install `neonize==0.5.2` exactly | PASS | `neonize.__version__ == "0.5.2"` |
| Terminal QR authentication | PASS | Paired at 21:52:09 |
| Session survives restart | PASS | `list`, `fetch`, `paginate`, and `deleted` resumed without a QR |
| `get_subscribed_newletters()` lists Channels | PASS | 1 Channel: `Test` |
| `get_newsletter_messages()` returns text | PASS | English and Arabic text returned |
| Caption extraction | PASS | `imageMessage` caption `اختبار صورة` extracted |
| Older pages via `before` | PASS | Latest 106–110; `before=106` gave 101–105; `before=101` gave 100; next page empty |
| Duplicate suppression | PASS | First run: 2 duplicate hashes. Second run: 8 duplicate IDs, 0 new |
| Deleted/contentless Post | PASS | Server ID 109 had `Message=False`; no crash |
| Empty text/caption skipped | PASS | Server IDs 104 and 106 had no extracted text |
| `stop()` exits cleanly | PASS | 234–531 ms; connect thread exited |
| Keyword filter matcher | NOT RUN | Deferred to Phase 5; no classifier code in the probe |

## Commands

```powershell
.\.venv\Scripts\python scripts\probe_whatsapp.py --data-dir .probe-data-2 --timeout 300 auth
.\.venv\Scripts\python scripts\probe_whatsapp.py --data-dir .probe-data-2 list
.\.venv\Scripts\python scripts\probe_whatsapp.py --data-dir .probe-data-2 fetch --count 20 --channel 1
.\.venv\Scripts\python scripts\probe_whatsapp.py --data-dir .probe-data-2 paginate --count 5 --pages 5 --channel 1
.\.venv\Scripts\python scripts\probe_whatsapp.py --data-dir .probe-data-2 deleted --count 20 --channel 1
```

## Authentication and Session

The first QR expired before it was scanned. A second attempt with a fresh `.probe-data-2` session succeeded.

```text
Successfully paired <redacted>:1@s.whatsapp.net
Login event: success
Successfully authenticated
Session bytes: 262144
stop() returned in 344 ms; connect thread alive=False
```

Every later command connected from the saved session without printing a QR. This confirms the separate session database and the `uuid="jobscraper-probe"` path work.

## Channel Listing

```text
Subscribed Channels: 1
  [1] Test
       jid=<redacted>@newsletter subscribers=0 state=Type: ACTIVE
```

Only already-followed Channels are listed. The probe cannot consume an invite link; the test Channel was followed manually on the test phone.

## Fetch and Pagination

The test Channel contained 11 items, server IDs 100–110.

```text
Latest page, count=5: 106, 107, 108, 109, 110
before=106:           101, 102, 103, 104, 105
before=101:           100
before=100:           empty
```

`before` is exclusive and returns older items. The observed order is newest first.

Extracted content included:

- `١١` — Arabic digits
- `اختبار` — Arabic text
- `Test 1` — English text
- `🫡` — emoji
- `اختبار صورة` — image caption
- `Mention` — extended text

## Deduplication

First full run:

```text
new=5, duplicate-hash=2, empty-text=2, contentless=1
```

Second full run:

```text
new=0, duplicate-id=8, empty-text=2, contentless=1
```

The repeated texts were `Test 1` and `اختبار`, each stored twice in the Channel. The normalized hash recognized them on the second run. No new Posts were stored.

The probe records contentless and empty Posts but does not store them as Posts. The Channel cursor still advanced to the highest server ID.

## Deleted and Contentless Posts

```text
server_id=104 kind=other          has_message=True  chars=0
server_id=105 kind=imageMessage   has_message=True  chars=11  text='اختبار صورة'
server_id=106 kind=imageMessage   has_message=True  chars=0
server_id=109 kind=absent         has_message=False chars=0
```

Server ID 109 is the deleted/contentless case. `Message` was absent. `neonize` 0.5.2 did not panic, and the probe skipped it. This is the case fixed by the optional `NewsletterMessage.Message` field and the encoder guard.

## Shutdown

After a successful session, `stop()` returned in 234–531 ms and the connect thread exited:

```text
stop() returned in 391 ms; connect thread alive=False
```

The earlier pre-auth timeout process hung and had to be killed. That was before a session existed; it is not the normal connected shutdown path.

## Notes and Limitations

- The probe is read-only. Test Posts were published manually from the phone.
- No WhatsApp timestamp is present on `NewsletterMessage`; production stores `first_seen_at`.
- Media without a caption is skipped. No OCR or media download is planned.
- The keyword matcher was not exercised by this probe. It is a pure function and belongs to Phase 5.
- FFmpeg is not required for text or caption fetching. It is only needed for media operations, which v1 does not use.
- The `Plaintext message … doesn't have byte content` warning appeared for the absent-message item. It was harmless.

## Verdict

Phase 0 passes for the fetch-only design. Proceed to Phase 1 with `neonize==0.5.2`, a separate session database, a scheduled `js fetch`, and server-ID cursor pagination.
