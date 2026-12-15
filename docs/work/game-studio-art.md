# Generated art for games: the art module (PR A)

Owner 2026-12-12: games get the look of ChatGPT-style games with Google image models: a CARTOON hero made from the customer's photo, and
illustrated stage backgrounds. This PR is the part that does not need the free-form studio (#732): the connector and the art module.
The wiring into `omni_prod/game_free` is PR B, after #732 is merged.

## What is here
- `omni_prod/providers/google_image.py`: a request can carry input images (`constraints.input_images`: `[{mime, data: base64}]`, at most 3, 4 MiB each,
  type checked against the bytes). **Without `constraints.input_images_consent` the connector refuses (`PermissionError`) and sends nothing.** The manifest
  records the pictures' sha256 and the consent text, never the bytes. Before this change the connector sent text only.
- `omni_prod/game_studio_art.py`: `OMNI_GAME_FREE_ART=off|owner` (default off; an unknown value raises), `art_enabled(account)` (the owner's own account only,
  `pricing.owner_account`), `generate(...)`: one hero (only with a photo AND a consent) on a flat #00ff00 background, and 5 stage backgrounds, through the one
  provider seam. The report (`ArtResult.report`) says what was done: `photo.sent` is `true`, `false` or `unknown` (the request left and did not come back whole),
  the photo's sha256 and the consent text, the provider's quote (`unknown` when unpriced, never a number), every picture's sha256 and bytes, and every failure
  with its reason. A failed picture is absent; nothing replaces it. `ArtPlan` and `run_plan` are what the builder will call.
- Prompts reuse `omni_prod/image_prompt.py` (`english_for`, `NEGATIVE`, `IMAGE_CAPABILITY`): no second prompt layer.

## What leaves our system (exactly)
To Google (the configured image model), for one build, only for the owner's account with the flag on: the English description of the game, and, when
the owner gave a photo, that one photo (re-sent once, for the hero request; the five background requests carry no picture). Nothing else. The photo's
bytes are never written to the report, the manifest or a log.

## What PR B needs (a small wiring change, after #732)
1. `worker_tasks.game_engine_for` (free branch): build `ArtPlan(provider=build_image_provider(os.environ, journal=PostgresSubmissionJournal(pool), artifact_store=store), translate=gateway_translator(gateway), photo=(bytes, mime), consent=consent_text(user_id))` when `art_enabled(user_id)`; stop loudly if no provider is configured. Skip `install_main_image` for an engine that carries its own pictures.
2. `game_free/builder.py`: call `run_plan` once per build (a repair round does not spend again), put the returned files under `assets/`, and tell the model the art exists.
3. `game_free/studio.js`, `art.js`, `assemble.py`, `probe.py`: `g.hero()` (chroma-key of the green in the browser), `g.stage(i)`, `Studio.art.sprite/backdrop` (null-safe), the page's `window.__art`, probe findings `art_not_loaded` and `art_unused`.
4. The upload wiring: the 'Uploaded image N attachment' lines read through the existing `AttachmentRepository` (owner and project checked, digest checked).
That work is written and tested on the local branch `claude/game-google-art-wiring` and will be rebased onto main after #732 merges.

## Not verified
A real Google call (no key, no paid call). The price of Google's image model is unknown to the code and is recorded as unknown.
