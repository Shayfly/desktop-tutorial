# Customer files: PDF and video (owner, 2026-12-28)

Built behind `OMNI_CUSTOMER_FILES` (`off` | `owner`; code default `off`; any other value raises). Off: nothing changes.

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
| Upload | 8 MiB, 30 pages | 40 MiB, 60 seconds |
| In the site | download link: file up to 1.5 MiB, 2 files. Text: up to 6,000 characters of approved lines | one video, re-encoded to at most 2.2 MiB |

10 files per project. WebM is refused with a sentence (its location data and length cannot be checked here as
strictly). A scanned PDF without text is said to be one; nothing is guessed.

## Cleaning
* PDF (pypdf, pure Python, in a child process with memory, CPU and time limits): encrypted is refused; the file is
  rewritten page by page, so document scripts, open actions and embedded files are not carried; page actions and all
  annotations are removed; a file that still holds any of them after that is refused. EXIF inside a JPEG image within
  the PDF is **not** removed.
* Video (pure Python on the API host, which has no ffmpeg): `udta`, `meta` and `uuid` boxes are blanked, and the
  samples of any track that is not picture or sound (where phones and action cameras write GPS) are zeroed.
* Video (worker, which has ffmpeg through `requirements-video.txt`): re-encoded to H.264/AAC with all metadata
  dropped, and a poster frame is cut.

## In the site
Code, never a model, writes the section: the approved lines (escaped), the download link, the player
(`controls preload="none" playsinline`, a poster, no autoplay). The model and the build's content gates see the site
without it, so a file's text is never read as an instruction. The tests start the delivered site and fetch each file.

## What the customer decides, and what is never guessed
No word of a chat message is read to decide anything about a file. Each file has its own card with explicit choices
(download button, read the text, show the video, where). The card stands outside the message box, so the next message is
processed as usual. For a named section, only one that fits is used: heading or id exactly those words, else the only
heading holding them; two that fit, or none, give a new section at the end headed by the customer's words.

## Games, and sites that cannot take a file
A project whose brief is a game answers 404 `files_for_websites`; the attach button then takes pictures only, and the
build adds nothing. A file never fails a paid build: a site without a page file, or with a server other than the
platform's own (model-written servers are not known to serve PDF or byte ranges), is delivered without the files and each
file's card says why; a file that cannot be read or does not fit is left out the same way.

## The version
The files are carried in the version as base64, at most 3 MiB together (about 4.2 million characters of the
8 million). No road exists today for a large file outside a version: preview, export and publication all read the
version. A larger video would need one (a new design, not built here).

## Storage cost (estimate)
Cloudflare R2, $0.015 per GB-month, no egress charge (`PRICING_AND_UNIT_ECONOMICS_V28.md`): a full project (10 videos
of 40 MiB) is 400 MiB, about $0.006 a month. Each version that carries files stores them again (up to 3 MiB).

## What must be set
* API host (Vercel): `OMNI_CUSTOMER_FILES=owner`. Without it the upload routes answer 404.
* Worker: `OMNI_CUSTOMER_FILES=owner`; `infra/worker-host/write-env.sh` writes it by default.
* Bucket: nothing.
