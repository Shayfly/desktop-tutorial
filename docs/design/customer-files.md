# Customer files: PDF and video (owner, 2026-12-28)

Built behind `OMNI_CUSTOMER_FILES` (`off` | `owner`; code default `off`; any other value is logged and read as off). Off: nothing changes.

## How a larger file reaches the bucket
Bounded parts through our own API. The browser sends the file in parts of at most 3 MiB, one request each (under the
4.5 MB body Vercel accepts). Each part is an object of the existing bucket (`OMNI_S3_*`). "Complete" reads the parts,
checks the whole file by its bytes, cleans it, stores one object and deletes the parts.

Rejected: a signed upload straight to the bucket. It needs a CORS rule on the bucket and the bucket's address in the
app's `connect-src`; a changed bucket setting is the owner's decision. S3 multipart is not used: its parts must be at
least 5 MiB, over the request limit.

No schema change: migration 038 allows only images, so a file's record is `meta.json` beside it, under
`customer-files/<account>/<project>/<file id>/`. The key carries the account and the project, so another account's id
points at nothing. Listing needs `list_objects_v2` on the existing key (standard S3; not verified against production).

## Limits
| | PDF | Video (MP4, MOV) |
|---|---|---|
| Upload | 8 MiB, 30 pages | 40 MiB, 60 seconds, picture up to 4096x2304 |
| In the site | download link: file up to 1.5 MiB, 2 files. Text: up to 6,000 characters of approved lines | one video, re-encoded to at most 2.2 MiB |

10 files per project. The browser says size, type and length before sending. WebM is refused with a sentence. A scanned
PDF without text is said to be one; nothing is guessed.

## Cleaning
* PDF (pypdf 7.4.2, in a child process with memory, CPU and time limits): encrypted is refused; rewritten page by page,
  so document scripts, open actions, attached files and their records and XMP metadata are not carried; a file that still
  holds any of them is refused. Text notes stay and are said on the card; hidden layers stay hidden and their text is not
  read. EXIF inside a JPEG image within the PDF is **not** removed.
* Video: `udta`, `meta` and `uuid` boxes are blanked and the samples of any track that is not picture or sound are
  zeroed (API host, no ffmpeg); the worker re-encodes to H.264/AAC with all metadata dropped and cuts a poster.

## In the site
Code, never a model, writes the section: approved lines (escaped, marked as data), the download link, the player
(`controls preload="none" playsinline`, a poster, no autoplay). The build's gates and the model see the site without it.

A build records its choice of files at its start; a resume and a continuation use that record. After the site exists,
the card's button places or removes files as a new version, by code: no model, no credits, and going back works.

A typed message about the files is read by one small model call, the same call that reads where the customer's own
pictures go. It answers per file (place, remove, nothing, not sure) with the customer's words; code checks that those
words are there and that the sentence does not forbid or ask (a short list of refusal words and the question mark, which
can only turn "do it" into a question, never into an action). Unsure, or no answer: one question with two buttons (update
the files as on their cards; my request is not about the files). Free only when the message holds nothing else but the
placement and courtesy; anything more runs as a paid change in the same request, the files placed or removed by code.

A named section is used only when exactly one fits. A game
project takes no files. A file never fails a paid build: a site that cannot take it is delivered without, and the card
says why.

## Not yet true on `claude/free-site-engine` (to change there)
`full_page.pin()` wraps `FullPageTransform` **outside** the customer-files transform, so it rewrites `app.py` with the
plain server (no PDF type, no range answers; on a first round with no `app.py` the files are left out) and restores
`media-src 'none'`. `pin()` must put `FullPageTransform` inside it:

```python
def pin(core, spec) -> None:
    from ..customer_files.site import Transform
    core.full_page.spec = spec
    current = getattr(core, 'repository_transform', None)
    if isinstance(current, Transform):
        if not isinstance(current._inner, FullPageTransform):
            current._inner = FullPageTransform(current._inner, core)
    elif not isinstance(current, FullPageTransform):
        core.repository_transform = FullPageTransform(current, core)
```

Ready on this side: `Transform` takes the files out before it calls what runs inside it and puts them back after, and a
change gives `guard_modification` and the business-kit guard the site without the files. The join itself is not merged and
has no test here (that branch is not in this one).

## What must be set
* API host (Vercel) and worker: `OMNI_CUSTOMER_FILES=owner` (`infra/worker-host/write-env.sh` writes it).
* Bucket: nothing.

---

# Plan: real phone sizes (not built; needs the owner)

**Why the limits are low:** the files travel inside the version (base64, 3 MiB together), and preview, export and
publication read the version.

**Change:** the version carries only a list `{name, sha256, size, type}`; the bytes live once in the bucket we already
have, under the project, named by their hash.

| Reader | How it gets the bytes |
|---|---|
| Published site | the release manifest names the hash; the sites app answers a range in pieces of at most 4 MiB (206; the browser asks for the next), and streams a whole-file download. The 4.5 MB response limit applies to answers that are not streamed. The 10 MiB snapshot cap stays for pages and excludes these files. |
| Preview | the preview proxy answers `/assets/148ai-cf*` itself, same code as above. Nothing large enters the sandbox. |
| Exported code | the ZIP is streamed, pulling each file from the bucket in chunks. |

* **Access:** a draft file only to the project's owner (the check used today); a public one only if the live release
  names it; unpublish or a deleted project closes it (the sites app already refuses those).
* **Versions and going back:** an old version names the same hash, so going back shows its own file.
* **Deletion:** removing a file takes it off the next version; the bytes stay while a version or release names them.
  Project deletion today is a soft delete with a retention window and **no job purges any object**, so a purge job is part of this.
  Owner's decision: also offer "remove everywhere", which leaves old versions with a "file removed" line.
* **Upload:** 3 MiB parts through our API mean about 200 requests for 600 MB. Recommended: signed multipart upload
  straight to the bucket. It needs a CORS rule on the bucket and its address in `connect-src` (owner's decision).
* **Worker:** download to disk, check, re-encode to 720p, store, delete the temporary file; a job of its own with its
  own time limit, so a long video never holds a build. Disk at least three times the upload limit. Encoding time and
  memory: **not measured**; measure on the worker host before fixing the limits.

**Proposed limits** (sizes of phone video are estimates): video up to 3 minutes and 600 MB upload (about 3 minutes of
4K at 30 fps), delivered at 720p, about 2.5 Mbit/s, so about 56 MB for 3 minutes (arithmetic); PDF 25 MiB, upload and
download, 100 pages. Keep the upload only until it is re-encoded.

**Cost**
| Item | Price | Source |
|---|---|---|
| R2 storage | $0.0185 per GB-month from 2027-01-01 (existing subscriptions: $0.015 until 2027-03-15) | developers.cloudflare.com/r2/pricing, read 2026-12-28 |
| R2 reads | $0.36 per million (10 million free) | same |
| R2 egress | free | same |
| Vercel transfer for bytes served by our function | **not checked** (vercel.com is not reachable from this session) | the repo records only "Pro $20/month plus usage" |

A full project (10 videos of 56 MB and 10 PDFs of 25 MB, 0.81 GB) is about $0.015 a month. 1,000 full views of one
3-minute video are about 56 GB of transfer: free from R2, billed by Vercel if our function sends it. So: serve pieces
through the function first (no settings change), and move video to a bucket address of its own (a custom domain on R2,
allowed in `media-src`; owner's decision) before it carries real traffic.

**Decisions for the owner:** direct upload (bucket CORS), a media domain, "remove everywhere", and the limits.
