#!/usr/bin/env bash
# Writes infra/worker-host/.env for docker compose on the worker host.
#
# Input: the GitHub secret WORKER_ENV in the environment variable of the same
# name. Adds the host-generated sandbox secret (bootstrap.sh) and the model
# catalog when the secret does not set them. Shared by every workflow that runs
# docker compose on the host, so they all see the same configuration (compose
# refuses to start without OMNI_SANDBOX_SHARED_SECRET). Writes mode 600 and
# prints variable names only, never values.
set -euo pipefail
cd "$(dirname "$0")"
umask 077
if [ -z "${WORKER_ENV:-}" ]; then echo "::error::GitHub secret WORKER_ENV is not set"; exit 1; fi
printf '%s\n' "$WORKER_ENV" | tr -d '\r' > .env
# Optional second secret WORKER_ENV_OVERRIDES: KEY=VALUE lines that replace the
# same keys from WORKER_ENV, so one value can be corrected without re-pasting
# the whole secret (GitHub secrets cannot be read back).
if [ -n "${WORKER_ENV_OVERRIDES:-}" ]; then
  overridden=""
  while IFS= read -r line; do
    case "$line" in ''|'#'*) continue;; esac
    name=${line%%=*}
    if ! [[ "$name" =~ ^[A-Z][A-Z0-9_]*$ ]] || [ "$name" = "$line" ]; then
      echo "::error title=WORKER_ENV_OVERRIDES::every line must be NAME=value with an upper-case NAME"; exit 1
    fi
    sed -i "/^${name}=/d" .env
    printf '%s\n' "$line" >> .env
    overridden="$overridden $name"
  done < <(printf '%s\n' "$WORKER_ENV_OVERRIDES" | tr -d '\r')
  echo "::notice title=WORKER_ENV_OVERRIDES::applied names:${overridden:- none}"
else
  echo "::notice title=WORKER_ENV_OVERRIDES::not set (empty), using WORKER_ENV only"
fi
# Values kept as their own GitHub secrets (OPENAI_API_KEY, ANTHROPIC_API_KEY,
# VENICE_API_KEY1, REPLICATE_API_TOKEN, UNSPLASH_ACCESS_KEY, OMNI_DATABASE_URL, OMNI_REDIS_URL). When the secret is set it REPLACES any
# value from WORKER_ENV(_OVERRIDES): the dedicated secret is the one to rotate.
# When it is empty the WORKER_ENV(_OVERRIDES) value, if any, stays. Names only,
# never values.
for key_name in OPENAI_API_KEY ANTHROPIC_API_KEY VENICE_API_KEY1 REPLICATE_API_TOKEN UNSPLASH_ACCESS_KEY OMNI_DATABASE_URL OMNI_REDIS_URL; do
  key_value="${!key_name:-}"
  if [ -n "$key_value" ]; then
    if grep -q "^${key_name}=." .env; then
      outcome="replaced the WORKER_ENV(_OVERRIDES) value"
    else
      outcome="added"
    fi
    sed -i "/^${key_name}=/d" .env
    printf '%s=%s\n' "$key_name" "$key_value" >> .env
    dedicated_from_secret="${dedicated_from_secret:-} ${key_name}"
    echo "::notice title=dedicated secrets::${key_name} from its GitHub secret (${outcome})"
  elif grep -q "^${key_name}=." .env; then
    echo "::notice title=dedicated secrets::${key_name} already present in WORKER_ENV(_OVERRIDES); its GitHub secret was not used (none is set)"
  elif [ "$key_name" = OMNI_DATABASE_URL ]; then
    echo "::notice title=dedicated secrets::${key_name} not set in its GitHub secret nor in WORKER_ENV(_OVERRIDES)"
  elif [ "$key_name" = OMNI_REDIS_URL ]; then
    echo "::notice title=dedicated secrets::${key_name} not set in its GitHub secret nor in WORKER_ENV(_OVERRIDES)"
  elif [ "$key_name" = REPLICATE_API_TOKEN ]; then
    echo "::notice title=dedicated secrets::${key_name} not set; image generation in builds stays NOT_CONFIGURED"
  elif [ "$key_name" = UNSPLASH_ACCESS_KEY ]; then
    echo "::notice title=dedicated secrets::${key_name} not set; the Unsplash photo picker stays NOT_CONFIGURED"
  else
    echo "::notice title=dedicated secrets::${key_name} not set; its catalog models stay NOT_CONFIGURED"
  fi
done
unset key_value
# The deployed commit (not a secret): stored with every stage result as its source commit.
sed -i '/^OMNI_SOURCE_COMMIT=/d' .env
echo "OMNI_SOURCE_COMMIT=${GITHUB_SHA:-unknown}" >> .env
grep -q '^OMNI_SANDBOX_SHARED_SECRET=.' .env || echo "OMNI_SANDBOX_SHARED_SECRET=$(cat /etc/omni/sandbox_secret)" >> .env
if ! grep -q '^OMNI_MODEL_CATALOG_JSON=.' .env; then
  sed -i '/^OMNI_MODEL_CATALOG_JSON=/d' .env
  echo "OMNI_MODEL_CATALOG_JSON=$(python3 -c 'import json;print(json.dumps(json.load(open("model-catalog.json")),separators=(",",":")))')" >> .env
fi
# Founder-only real-model intake. Turn on only for staging, and never override
# an explicit WORKER_ENV(_OVERRIDES) operator choice (e.g. OMNI_INTAKE_MODEL=0).
# This does not make any model call: durable Vercel intake reservations still
# enforce $0.005/message, $0.05/project, $0.15/day on the preview branch.
if grep -qx 'OMNI_ENV=staging' .env && ! grep -q '^OMNI_INTAKE_MODEL=' .env; then
  echo 'OMNI_INTAKE_MODEL=1' >> .env
  echo "::notice title=staging-intake::founder-only intake model enabled for the dedicated worker"
fi
# Which catalog models can route (names and key presence only, never values).
python3 - <<'PY' || true
import json
env = {}
for line in open(".env", encoding="utf-8"):
    if "=" in line and not line.startswith("#"):
        k, v = line.rstrip("\n").split("=", 1)
        env[k] = v
try:
    items = json.loads(env.get("OMNI_MODEL_CATALOG_JSON", "[]"))
    rows = [f"{i.get('name')}={'CONFIGURED' if env.get(i.get('api_key_env', ''), '').strip() else 'NOT_CONFIGURED'}" for i in items]
    print("::notice title=model catalog::" + " ".join(rows))
except Exception as exc:
    print(f"::warning title=model catalog::could not read the catalog: {type(exc).__name__}")
PY
# Preview edge defaults (non-secret). The public IP is the host's own egress
# address; sslip.io resolves <anything>.<ip-with-dashes>.sslip.io to it.
if ! grep -q '^OMNI_PREVIEW_HOST_SUFFIX=.' .env; then
  ip=$(curl -fsS --max-time 10 https://checkip.amazonaws.com | tr -d '[:space:]' || true)
  if [[ "$ip" =~ ^[0-9]+\.[0-9]+\.[0-9]+\.[0-9]+$ ]]; then
    echo "OMNI_PREVIEW_HOST_SUFFIX=${ip//./-}.sslip.io" >> .env
  else
    echo "::warning title=preview::could not determine the public IP; previews stay unconfigured"
  fi
fi
suffix=$(sed -n 's/^OMNI_PREVIEW_HOST_SUFFIX=//p' .env | head -n 1)
grep -q '^OMNI_PREVIEW_RUNTIME_HOST=.' .env || echo "OMNI_PREVIEW_RUNTIME_HOST=$(hostname | tr -c 'A-Za-z0-9-\n' '-')" >> .env
if [ -n "$suffix" ] && ! grep -q '^PREVIEW_DOMAIN_TEMPLATE=.' .env; then
  echo "PREVIEW_DOMAIN_TEMPLATE=https://{preview_id}.${suffix}" >> .env
fi
# Non-secret build knobs, published with their values so a limit lower than a
# real build needs is visible in the deploy (rehearsal 2026-10-08 used 17 calls).
# 150 since 2026-11-09: agentic repair spends up to 6 calls per round (bld_c85cca89 hit 40 at $1.27). The
# build's dollar cap still bounds spend; this only stops a runaway loop.
grep -q '^OMNI_EXTERNAL_CALLS_PER_BUILD=.' .env || echo "OMNI_EXTERNAL_CALLS_PER_BUILD=150" >> .env
# Owner 2026-11-29 ("תקלות נרשמות רק אצלנו"): build incidents are recorded in our own system only. record = no GitHub
# issue repo and no token. A value from WORKER_ENV or a secret wins; the code default (unset = off) is unchanged.
grep -q '^OMNI_BUILD_INCIDENTS=.' .env || echo "OMNI_BUILD_INCIDENTS=record" >> .env
# Project memory M2b (coordinator decision 2026-12-20 under the owner's V10 order to build project memory). `record` runs
# for the OWNER's account only (memory.effective_project_memory_mode; any other account is off). For each of his builds and
# changes it reads that project's rows and writes evidence_json['project_memory'] = sha256, size, sections, missing (no
# text); for each of his changes that reaches READY_FOR_REVIEW it also writes evidence_json['fix_marks']: up to 8 lines of
# the code the change added and up to 8 acceptance-criterion texts, through secret_redaction.redact. That evidence is
# returned to the project's owner by the change's status API. No model call, no spend. Only the literal `record` is written
# here; `inject` (the digest reaching a model) is the owner's decision (H4). A value from WORKER_ENV or a secret wins; a
# wrong one stops the worker at start (omni_prod/worker.py), not a customer build. To turn it off: OMNI_PROJECT_MEMORY=off
# in WORKER_ENV or WORKER_ENV_OVERRIDES, then a redeploy that recreates the container (this file is rewritten each run).
grep -q '^OMNI_PROJECT_MEMORY=' .env || echo "OMNI_PROJECT_MEMORY=record" >> .env
# The owner 2026-11-29 (games for him first): the 2D game builder is on for HIS account only (OMNI_OUTPUT_GAME=owner; the
# code default is off, `all` is a separate decision). A value from WORKER_ENV or a secret wins. OMNI_GAME_ART: see the Google
# image block below (2026-12-14, `owner`).
grep -q '^OMNI_OUTPUT_GAME=.' .env || echo "OMNI_OUTPUT_GAME=owner" >> .env
# The owner 2026-12-15 ("מאשר תמיד לגבי הדגל כי אם אין בניה אין תשלום ורק מתי שאני בונה יש תשלום"): the web-app design-and-code contract (omni_prod/app_design) is on for
# HIS account only (OMNI_WEBAPP_QUALITY=owner; the code default is off, `all` is a separate decision). A value from WORKER_ENV or a
# secret wins. The gate warns (CALIBRATING); the generator is told the contract.
grep -q '^OMNI_WEBAPP_QUALITY=.' .env || echo "OMNI_WEBAPP_QUALITY=owner" >> .env
# The owner 2026-12-15 ("מאשר תמיד לגבי הדגל כי אם אין בניה אין תשלום ורק מתי שאני בונה יש תשלום"): the free game studio
# (omni_prod/game_free, #732) is on for HIS account only (OMNI_GAME_FREE=owner: pricing.owner_account, never a list; the code
# default is off, there is no `all`, an unknown value raises). A value from WORKER_ENV or a secret wins; `off` in
# WORKER_ENV_OVERRIDES and a redeploy turns it off. Not widened until S1 and S2 of #732 are fixed.
grep -q '^OMNI_GAME_FREE=.' .env || echo "OMNI_GAME_FREE=owner" >> .env
# The owner 2026-12-16 ("יש אישור לא צריך מפתח כבר יש"): real generated art for the free game studio (omni_prod/game_studio_art, #765) is on
# for HIS account only (OMNI_GAME_FREE_ART=owner: pricing.owner_account, never a list; the code default is off). Caps stay in the code
# (game_studio_art: MAX_IMAGES, MAX_IMAGE_USD, MAX_BUILD_USD), checked before every submit, fail closed. A value from WORKER_ENV or a secret wins; `off` in
# WORKER_ENV_OVERRIDES and a redeploy turns it off. The image provider is the Google block below (its key is already set).
grep -q '^OMNI_GAME_FREE_ART=.' .env || echo "OMNI_GAME_FREE_ART=owner" >> .env
# The owner 2026-12-22 ("אז תפרוס כל מה שאתה יכול שנוכל להתקדם"): a free-form change to a game that was already built (game_free/edit.py, stage 1: no new
# picture) is on for HIS account only (OMNI_GAME_FREE_EDIT=owner: pricing.owner_account; the code default is off and an unknown value raises). A value from
# WORKER_ENV or a secret wins; `off` in WORKER_ENV_OVERRIDES and a redeploy turns it off.
grep -q '^OMNI_GAME_FREE_EDIT=.' .env || echo "OMNI_GAME_FREE_EDIT=owner" >> .env
# The owner 2026-12-22 ("אז תפרוס כל מה שאתה יכול שנוכל להתקדם"): the playtest pass of the free game's probe (game_free/probe.py playtest, #884) is on for HIS
# account only (OMNI_GAME_PLAYTEST=owner: pricing.owner_account; the code default is off and an unknown value raises). Information only: its findings never fail a build.
# Since #895 the measured result is printed before the pass starts and the pass gives up after PLAYTEST_BUDGET_SECONDS, so a pass that hangs or dies costs time and
# not the build. No model call and no picture. A value from WORKER_ENV or a secret wins; `off` in WORKER_ENV_OVERRIDES and a redeploy turns it off.
grep -q '^OMNI_GAME_PLAYTEST=.' .env || echo "OMNI_GAME_PLAYTEST=owner" >> .env
# The owner 2026-12-21 ("מאשר אפשרות א": a cap of 0.30 USD a build) and 2026-12-22 ("אז תפרוס כל מה שאתה יכול שנוכל להתקדם"): gemini-3.8-flash looks at the
# playtest's pictures (game_free/playtest_review.py, #900) for HIS account only (OMNI_GAME_PLAYTEST_REVIEW=owner; it needs the playtest above; the code default is off
# and an unknown value raises). Information only: it never fails a build. The cap is held in the submission journal, across restarts. `off` in WORKER_ENV_OVERRIDES
# and a redeploy turns it off.
grep -q '^OMNI_GAME_PLAYTEST_REVIEW=.' .env || echo "OMNI_GAME_PLAYTEST_REVIEW=owner" >> .env
# The owner 2026-12-23 (in chat: "כן", to turning on the reviewer that returns defects to repair, up to about 1 USD a game, an estimate): a concrete finding the
# picture reviewer is sure of in two looks goes back to the game's repairer before delivery (game_free/picture_returns.py, #914) for HIS account only
# (OMNI_GAME_PLAYTEST_RETURNS=owner; it needs the playtest and the reviewer above; the code default is off and an unknown value raises). At most two returns, no picture
# is bought, and a revision that is not better is dropped for the version that passed. `off` in WORKER_ENV_OVERRIDES and a redeploy turns it off.
grep -q '^OMNI_GAME_PLAYTEST_RETURNS=.' .env || echo "OMNI_GAME_PLAYTEST_RETURNS=owner" >> .env
# The owner 2026-12-23, after playing his own fighting game on an iPhone (relayed by the coordinator): always a stick at the left, smaller action buttons, hits that are seen, no control that does
# nothing, and a movement game played sideways with a nearer view (omni_prod/game_free/flag.py) for HIS account only (OMNI_GAME_PHONE_PLAY=owner; the code default is off and an unknown value
# raises). It buys no picture and no video. A value from WORKER_ENV or a secret wins; `off` in WORKER_ENV_OVERRIDES and a redeploy turns it off.
grep -q '^OMNI_GAME_PHONE_PLAY=.' .env || echo "OMNI_GAME_PHONE_PLAY=owner" >> .env
# The owner 2026-12-28 ("כן": extend the reviewers that exist, no new judge, no new paid repair, his account only, cents a build): the brief judge, REPORT ONLY
# (omni_prod/brief_judge.py): what of his request is seen in the built site or game, and which buttons and menus do not work, in the build summary. HIS account only
# (OMNI_BRIEF_JUDGE=owner: pricing.owner_account; the code default is off and an unknown value raises). It never fails or repairs a build. A game's looks stay under the
# 0.30 USD of the picture review. `off` in WORKER_ENV_OVERRIDES and a redeploy turns it off.
grep -q '^OMNI_BRIEF_JUDGE=.' .env || echo "OMNI_BRIEF_JUDGE=owner" >> .env
# The owner 2026-12-28 ("כן, תתקן את החסימה בחשבון שלי ותמשיך בכול הכוח"): "a game like Pokemon" is built with original names and characters instead of being stopped by the
# rights gate after it was paid for (omni_prod/rights_meaning.py), for HIS account only (OMNI_RIGHTS_BY_MEANING=owner: pricing.owner_account; the code default is off and an
# unknown value raises). The decision is made on the API, before the build: the API host (Vercel) needs the same value, AFTER this worker runs it. With the worker alone
# nothing changes; with the API alone the old gate still judges. `off` in WORKER_ENV_OVERRIDES and a redeploy turns it off.
grep -q '^OMNI_RIGHTS_BY_MEANING=.' .env || echo "OMNI_RIGHTS_BY_MEANING=owner" >> .env
# The owner 2026-12-23 (in chat: "כן וגם כלים לכותב הקוד זה נשמע מעולה", and "מאשר" to this line): the agent that writes the code runs its first version, reads the
# errors, looks at the screenshots and edits it before the gates (codegen_tools.py, #916, #931) for HIS account only (OMNI_CODEGEN_TOOLS=owner; the code default is off
# and an unknown value raises). Up to 3.00 USD a build, held before every request. Games and sites on the section library get no tools; when the tools break, the build
# goes on with the best version that was run. `off` in WORKER_ENV_OVERRIDES and a redeploy turns it off.
grep -q '^OMNI_CODEGEN_TOOLS=.' .env || echo "OMNI_CODEGEN_TOOLS=owner" >> .env
# The owner 2026-12-21 (animation option 1: a frame sheet from Google) and 2026-12-22 ("אז תפרוס כל מה שאתה יכול שנוכל להתקדם"): the hero's walk and action are
# drawn as sheets of four frames (game_studio_art, #888, #896). The value is `on`, not `owner`: the sheets exist only where the generated art runs, and that is
# OMNI_GAME_FREE_ART=owner above. 2 pictures more for each hero (each asked again at most once), inside the same caps of MAX_IMAGES and MAX_BUILD_USD; a sheet
# that fails leaves the standing picture. `off` in WORKER_ENV_OVERRIDES and a redeploy turns it off.
grep -q '^OMNI_GAME_SHEETS=.' .env || echo "OMNI_GAME_SHEETS=on" >> .env
# The owner 2026-12-22/23 (approved in chat, relayed by the coordinator): Google's video animates the characters and stage backgrounds of the free game studio
# (omni_prod/game_video, game_motion) for HIS account only (OMNI_GAME_VIDEO=owner: pricing.owner_account, never a list; the code default is off and an unknown value
# raises). PAID: one clip per motion and per moving background, under the one cap of the build's pictures and video (game_video.MAX_BUILD_USD, 20 USD), checked before
# every submit. It needs the generated art above (OMNI_GAME_FREE_ART=owner: with the art `off` and this on, the owner's game build stops and says so), the GEMINI_API_KEY
# of the image block below and the provider chosen here (OMNI_MEDIA_PROVIDER_VIDEO, read by game_video.open_studio alone; site builds ask no clip). A value from
# WORKER_ENV or a secret wins; OMNI_GAME_VIDEO=off in WORKER_ENV_OVERRIDES and a redeploy turns it off.
grep -q '^OMNI_GAME_VIDEO=.' .env || echo "OMNI_GAME_VIDEO=owner" >> .env
# The owner 2026-12-27 ("Venice ON"), the cap raised by him on 2026-12-28 ("תעשה תקרה של $10"): every clip of a game is asked of Venice (providers/venice_video.py: minimax-h3-max-turbo, 480p, 5 s)
# in place of Google's video above; who gets video is still OMNI_GAME_VIDEO=owner. PAID: at most 10 USD and 66 clips a build (venice_video.TRIAL_MAX_USD, counted in the
# durable journal before every request). The moving stage backgrounds are asked of Google (their loop needs an end frame the Venice model does not take; the owner 2026-12-27),
# in the same journal and under the same 10 USD: without GEMINI_API_KEY the backgrounds stay still. Venice needs the VENICE_API_KEY1 secret. A value from WORKER_ENV or a
# secret wins; OMNI_MEDIA_PROVIDER_VIDEO=google_video in WORKER_ENV_OVERRIDES and a redeploy goes back to Google.
grep -q '^OMNI_MEDIA_PROVIDER_VIDEO=.' .env || echo "OMNI_MEDIA_PROVIDER_VIDEO=venice_video" >> .env
if grep -qx 'OMNI_MEDIA_PROVIDER_VIDEO=venice_video' .env && grep -qx 'OMNI_GAME_VIDEO=owner' .env && ! grep -q '^VENICE_API_KEY1=.' .env; then
  echo "::warning title=video-provider::OMNI_MEDIA_PROVIDER_VIDEO is venice_video but VENICE_API_KEY1 is not set: the owner's games are built with NO character clips (the moving backgrounds of Google are still asked). Add the GitHub secret VENICE_API_KEY1 and redeploy, or set OMNI_MEDIA_PROVIDER_VIDEO=google_video in WORKER_ENV_OVERRIDES."
fi
# The owner 2026-12-24: the game's clips are asked in 360p (about a third of the 720p price, an estimate; a clip is carried at 384 px at most). A value from
# WORKER_ENV or a secret wins; OMNI_GAME_VIDEO_RESOLUTION=720p in WORKER_ENV_OVERRIDES and a redeploy goes back.
grep -q '^OMNI_GAME_VIDEO_RESOLUTION=.' .env || echo "OMNI_GAME_VIDEO_RESOLUTION=360p" >> .env
# The owner 2026-12-24 (the game's motions were jumpy on his iPhone; each action as its own short video): the clips Google already made are also carried as MP4 and played
# (OMNI_GAME_CLIPS=owner: HIS account only; the code default is off and an unknown value raises). No new request and no new cost. A value from WORKER_ENV or a secret wins;
# OMNI_GAME_CLIPS=off in WORKER_ENV_OVERRIDES and a redeploy turns it off.
grep -q '^OMNI_GAME_CLIPS=.' .env || echo "OMNI_GAME_CLIPS=owner" >> .env
# The owner 2026-12-20 ("גוגל יצייר את הכול ! ... וכל מה שיש לנו", relayed by the coordinator): Google draws the site's own visuals (omni_prod/site_art:
# a missing hero, the brand symbol and icons of a site with no logo kit, the share scene) for HIS account only (OMNI_SITE_ART=owner: pricing.owner_account,
# never a list; the code default is off and an unknown value raises). Caps stay in the code (site_art: MAX_SITE_IMAGES, MAX_IMAGE_USD, MAX_BUILD_USD), checked
# before every submit; a hero that fails stops the build (#887). A value from WORKER_ENV or a secret wins; `off` in WORKER_ENV_OVERRIDES and a redeploy turns it off.
grep -q '^OMNI_SITE_ART=.' .env || echo "OMNI_SITE_ART=owner" >> .env
# The owner 2026-12-22 ("אז תפרוס כל מה שאתה יכול שנוכל להתקדם"): the motion pack of a site (omni_prod/site_motion, #886: sections and lists arrive one by one,
# numbers count up, a slow zoom on the hero picture) is on for HIS account only (OMNI_SITE_MOTION=owner: pricing.owner_account, never a list; the code default is
# off and an unknown value raises). No model call and no picture. A value from WORKER_ENV or a secret wins; `off` in WORKER_ENV_OVERRIDES and a redeploy turns it off.
grep -q '^OMNI_SITE_MOTION=.' .env || echo "OMNI_SITE_MOTION=owner" >> .env
# The owner 2026-12-19 ("no manual steps"): the reading of a picture he uploads (omni_prod/image_reading, P1+P2 #803) is on for HIS account only
# (OMNI_IMAGE_READING=on: the code checks pricing.owner_account too; the code default is off and an unknown value raises). A value from
# WORKER_ENV or a secret wins; `off` in WORKER_ENV_OVERRIDES and a redeploy turns it off. It also needs the reservation service and the cap of
# the host (the reading says `not_connected` without them); this line sets neither.
grep -q '^OMNI_IMAGE_READING=.' .env || echo "OMNI_IMAGE_READING=on" >> .env
# The owner 2026-12-12 ("תחבר את ננו בננה במקום רפליקייט. אני לא רוצה שרפליקייט יהיה"): Google (Nano Banana) is the image
# provider of the worker. The model is gemini-nano-banana-2.1 (first of DIRECT_IMAGE_MODELS in omni_prod/model_discovery.py and the
# successor named for imagen-4.0 in omni_prod/intelligence/lifecycle.py). With OMNI_GOOGLE_IMAGE_MODEL set the code never calls
# Replicate (build_image_provider selects Google first and refuses loudly when the key is missing; nothing falls back). A value
# from WORKER_ENV or a secret wins. The per-image price is the owner's decision of 2026-12-13 ("אשר מחיר 0.0336 לתמונה"): $0.0336
# an image (1K), source the Google pricing page, so every image is quoted at it and counted against the build's money bounds
# instead of being `unpriced` ($0). Resolutions 2K/4K are NOT approved. OMNI_GOOGLE_IMAGE_COMMERCIAL_USE=true is the operator's declaration that the output may be sold.
# Note 2026-12-28: website engine pictures are asked at 2K per request (sites only), under the owner's order (at least 780p, up to 0.35 USD a picture, 3 USD a build; STATUS.md).
grep -q '^OMNI_GOOGLE_IMAGE_MODEL=.' .env || echo "OMNI_GOOGLE_IMAGE_MODEL=gemini-nano-banana-2.1" >> .env
grep -q '^OMNI_GOOGLE_IMAGE_MAXIMUM_USD=.' .env || echo "OMNI_GOOGLE_IMAGE_MAXIMUM_USD=0.0336" >> .env
grep -q '^OMNI_GOOGLE_IMAGE_PRICE_SOURCE=.' .env || echo "OMNI_GOOGLE_IMAGE_PRICE_SOURCE=https://ai.google.dev/gemini-api/docs/pricing" >> .env
grep -q '^OMNI_GOOGLE_IMAGE_COMMERCIAL_USE=.' .env || echo "OMNI_GOOGLE_IMAGE_COMMERCIAL_USE=true" >> .env
# The owner 2026-12-14 ("תחבר את גוגל, את הגרפיקת משחקים ומה שצריך"): Google draws the art of HIS 2D games (OMNI_GAME_ART=owner:
# provider art for the owner's account alone, every other account keeps the deterministic art; the code default stays
# procedural; an unknown value raises). The sprites (player, enemy, item) are transparent PNGs from the transparent model
# (gemini-nano-banana-3, native alpha; a game asks it only through OMNI_GAME_ART), at the owner's approved 1K price 0.0336 an
# image (2026-12-13; Google lists the same 1K price for this model). At most 5 images a game: 5 x 0.0336 = 0.168 USD.
# A value from WORKER_ENV or a secret wins; OMNI_GAME_ART=procedural in WORKER_ENV_OVERRIDES and a redeploy turns it off.
grep -q '^OMNI_GAME_ART=.' .env || echo "OMNI_GAME_ART=owner" >> .env
grep -q '^OMNI_GOOGLE_IMAGE_TRANSPARENT_MODEL=.' .env || echo "OMNI_GOOGLE_IMAGE_TRANSPARENT_MODEL=gemini-nano-banana-3" >> .env
grep -q '^OMNI_GOOGLE_IMAGE_TRANSPARENT_MAXIMUM_USD=.' .env || echo "OMNI_GOOGLE_IMAGE_TRANSPARENT_MAXIMUM_USD=0.0336" >> .env
# GEMINI_API_KEY may also be its own GitHub secret; when set it replaces the WORKER_ENV value, when empty the WORKER_ENV value stays.
if [ -n "${GEMINI_API_KEY:-}" ]; then
  sed -i '/^GEMINI_API_KEY=/d' .env
  printf 'GEMINI_API_KEY=%s\n' "$GEMINI_API_KEY" >> .env
  echo "::notice title=dedicated secrets::GEMINI_API_KEY from its GitHub secret"
fi
if grep -q '^OMNI_GOOGLE_IMAGE_MODEL=.' .env && ! grep -q '^GEMINI_API_KEY=.' .env; then
  echo "::warning title=image-provider::OMNI_GOOGLE_IMAGE_MODEL is set but GEMINI_API_KEY is not: a build that needs an image FAILS with NOT_CONFIGURED (no image is made and Replicate is not used). Add the GitHub secret GEMINI_API_KEY (or GEMINI_API_KEY in WORKER_ENV) and redeploy."
fi
# The owner 2026-12-01 turned the upgrades on. A value from WORKER_ENV or a secret wins, and any of them goes back to its old
# behaviour with `off` in WORKER_ENV_OVERRIDES and a redeploy; the code default of each is off (an unknown value raises).
#   OMNI_SITE_PAGES        a site of pages, but only for a request that asks for a catalogue or several pages (site_plans.json)
#   OMNI_REVIEW_FULL_PAGE  the reviewers get every page of the site whole
#   OMNI_APPLE_COMPLETION  G-APPLE completes a palette of under four colours and runs
#   OMNI_PROMPT_CACHE      prompt cache for the repair loop (native Anthropic requests)
#   OMNI_STAGE_ROUTING     owner = the owner's account builds with a model per stage (Fable, Opus, Sonnet); nobody else
for upgrade in OMNI_SITE_PAGES=on OMNI_REVIEW_FULL_PAGE=on OMNI_APPLE_COMPLETION=on OMNI_PROMPT_CACHE=on OMNI_STAGE_ROUTING=owner; do
  grep -q "^${upgrade%%=*}=." .env || echo "$upgrade" >> .env
done
# The owner 2026-12-13 ("תמזג ותפעיל"): the website crew (art director, page developer, reviewer; omni_prod/site_content) works on
# the OWNER's account alone, other accounts' builds are unchanged (the code has no `all`; an unknown value raises). A value from
# WORKER_ENV or a secret wins; `off` in WORKER_ENV_OVERRIDES and a redeploy turns it off.
grep -q '^OMNI_SITE_CREW=.' .env || echo "OMNI_SITE_CREW=owner" >> .env
# The owner 2026-12-14 ("the design crew must be in EVERY build ... Unify the routes into ONE route"): the crew also works on
# the code builder (omni_prod/site_content/crew_stage.py), for the OWNER's account alone (it needs OMNI_SITE_CREW=owner too).
grep -q '^OMNI_SITE_CREW_CODE=.' .env || echo "OMNI_SITE_CREW_CODE=owner" >> .env
# One-route PR 2: the crew's reviewer looks at the code builder's product after every gate passed and may return it to the
# developer twice (omni_prod/site_content/crew_review.py), for the OWNER's account alone (it needs OMNI_SITE_CREW_CODE=owner).
grep -q '^OMNI_SITE_CREW_CODE_REVIEW=.' .env || echo "OMNI_SITE_CREW_CODE_REVIEW=owner" >> .env
# The owner 2026-12-14 (build bld_590d9bc2, brief "image repair"): the build rescue (omni_prod/pricing.build_rescue: image markers
# built at run time, a rotating repair strategy, the A26 phone-scanner guard, a specific customer message) works on the OWNER's
# account alone (the code has no `all`; an unknown value raises; the code default is off). A value from WORKER_ENV or a secret
# wins; `off` in WORKER_ENV_OVERRIDES and a redeploy turns it off.
grep -q '^OMNI_BUILD_RESCUE=.' .env || echo "OMNI_BUILD_RESCUE=owner" >> .env
# The owner 2026-12-14, of games ("צוות העיצוב יתחיל לעבוד על זה"): the crew's art director also briefs the 2D game builder
# (omni_prod/site_content/crew_game.py), for the OWNER's account alone (it needs OMNI_SITE_CREW=owner too).
grep -q '^OMNI_SITE_CREW_GAME=.' .env || echo "OMNI_SITE_CREW_GAME=owner" >> .env
# The website engine (docs/design/site-engine.md; section 11 item 2 is the owner's yes or no, so this is a commit of its own): the
# owner's content sites are written whole by the developer (site_content/full_page.py), for HIS account alone (it needs the three
# crew flags above). The API host needs the same value, set in its own settings, or no request is read (site_content/reading.py).
# A value from WORKER_ENV or a secret wins; `off` in WORKER_ENV_OVERRIDES and a redeploy turns it off.
grep -q '^OMNI_SITE_FULL_PAGE=.' .env || echo "OMNI_SITE_FULL_PAGE=owner" >> .env
# The owner 2026-12-27 ("תחתום, תמזג, תפעיל את הכל"): four more upgrades on HIS account only. Each reader takes pricing.owner_account, the code default of each is off
# and an unknown value raises. A value from WORKER_ENV or a secret wins; `off` in WORKER_ENV_OVERRIDES and a redeploy turns it off.
# OMNI_BUSINESS_KIT is NOT here: its check can stop a build, and the owner approved the list without it (2026-12-27).
#   OMNI_GAME_DRAWN_RETURN    owner: a game that still draws a world or a character with code goes back to its repairer once (one more model answer)
#   OMNI_GAME_DEPTH           owner: two depth layers for every stage of a game (two pictures a stage, inside the caps of the build's art)
#   OMNI_SITE_DESIGN_LANGUAGE owner: the art director also names the project's design language (it needs OMNI_SITE_CREW=owner above)
#   OMNI_SKILL_CHECKS         report: the skills' checks are written into the build evidence; no repair is asked for (the value names no account: the code is owner only)
for more in OMNI_GAME_DRAWN_RETURN=owner OMNI_GAME_DEPTH=owner OMNI_SITE_DESIGN_LANGUAGE=owner OMNI_SKILL_CHECKS=report; do
  grep -q "^${more%%=*}=." .env || echo "$more" >> .env
done
# The owner 2026-12-28 (3 action buttons asked, 2 delivered, both punching): up to four action buttons that do what was asked, on HIS account only. The code default is off and an unknown
# value raises. A value from WORKER_ENV or a secret wins; `off` in WORKER_ENV_OVERRIDES and a redeploy turns it off.
grep -q '^OMNI_GAME_BUTTONS=.' .env || echo "OMNI_GAME_BUTTONS=owner" >> .env
# The owner 2026-12-28 (continue a built game: more stages, enemies, backgrounds and clips, up to 10 USD of video per addition, an estimate before it starts), on HIS account only.
# The code default is off and an unknown value raises. THE SITE GOES FIRST: OMNI_GAME_CONTINUE=owner on the web host (Vercel production), live, and only then this worker release
# (game_free/flag.py continue_enabled has the reason and what each host says when it is alone). Off is the reverse: this worker first (`off` in WORKER_ENV_OVERRIDES and a redeploy),
# with no addition queued, then the site. A value from WORKER_ENV or a secret wins.
grep -q '^OMNI_GAME_CONTINUE=.' .env || echo "OMNI_GAME_CONTINUE=owner" >> .env
# CEO 2026-11-09: a lower value pasted earlier into WORKER_ENV (40) must not keep stopping builds; raise it to the
# floor and say so. OMNI_EXTERNAL_CALLS_FLOOR=0 keeps whatever WORKER_ENV says.
floor="${OMNI_EXTERNAL_CALLS_FLOOR:-150}"
calls=$(sed -n 's/^OMNI_EXTERNAL_CALLS_PER_BUILD=//p' .env | tail -n 1)
if [ "$floor" != "0" ] && [[ "$calls" =~ ^[0-9]+$ ]] && [ "$calls" -lt "$floor" ]; then
  sed -i '/^OMNI_EXTERNAL_CALLS_PER_BUILD=/d' .env
  echo "OMNI_EXTERNAL_CALLS_PER_BUILD=$floor" >> .env
  echo "::notice title=build-knobs::OMNI_EXTERNAL_CALLS_PER_BUILD raised from $calls to $floor (dollar cap unchanged)"
fi
knobs=$(grep -E '^(OMNI_EXTERNAL_CALLS_PER_BUILD|OMNI_EXTERNAL_BUDGET_USD|OMNI_MAX_REPAIR_ROUNDS|OMNI_MODEL_ROUTING|OMNI_MODEL_MIN_QUALITY|OMNI_MODEL_TASK_MIN_QUALITY|OMNI_ZERO_COST_MODE|OMNI_ALLOW_EXTERNAL_FALLBACK)=' .env | tr '\n' ' ')
echo "::notice title=build-knobs::${knobs:-none set}"
echo "Configured variable names:"; cut -d= -f1 .env | grep -v '^#' | grep . | sort | tr '\n' ' '; echo

# Shape checks, reported by variable NAME and length only (never values).
# Golden E2E #1 (2026-10-07): a build passed generation and sandbox
# verification and then failed at the very end on R2 with "Credential access
# key has length 34, should be 32" -- a pasted value had extra characters.
# 2026-11-06: a value that came from its own GitHub secret must be fixed THERE, not in WORKER_ENV
# (deploy 149 told the owner to edit WORKER_ENV for a quoted OMNI_REDIS_URL that came from secret OMNI_REDIS_URL).
secret_for() { case " ${dedicated_from_secret:-} " in *" $1 "*) echo "secret $1";; *) echo "WORKER_ENV";; esac; }
problems=0
while IFS= read -r line; do
  case "$line" in ''|'#'*) continue;; esac
  name=${line%%=*}; value=${line#*=}
  if [[ "$value" =~ ^[[:space:]] || "$value" =~ [[:space:]]$ ]]; then
    echo "::error title=$(secret_for "$name")::${name} has spaces before or after the value"; problems=1
  fi
  if [[ "$value" =~ ^[\"\'] || "$value" =~ [\"\']$ ]]; then
    echo "::error title=$(secret_for "$name")::${name} is wrapped in quotes; paste the value without quotes"; problems=1
  fi
  if printf '%s' "$value" | LC_ALL=C grep -q '[^ -~]'; then
    echo "::error title=WORKER_ENV::${name} contains invisible or non-ASCII characters (often copied from a web page); type or re-copy the value"; problems=1
  fi
done < .env
# C23 (founder 2026-10-20): secret LENGTHS block the deploy (they were warnings). Only lengths the code itself
# requires, and only for values known to pass today (storage-probe and sandbox-probe PASS in deploy 39472683855):
#   OMNI_S3_ACCESS_KEY / OMNI_S3_SECRET_KEY on an R2 endpoint: 32 / 64 characters (R2 credential format)
#   OMNI_SANDBOX_SHARED_SECRET: at least 32 (omni_prod/sandbox_service.py:52 refuses every run below that)
# Reported by name and length only; the value itself is never printed.
length_error() { echo "::error title=WORKER_ENV::$1"; problems=1; }
if grep -q '^OMNI_S3_ENDPOINT=.*r2\.cloudflarestorage\.com' .env; then
  ak=$(sed -n 's/^OMNI_S3_ACCESS_KEY=//p' .env | head -n 1); sk=$(sed -n 's/^OMNI_S3_SECRET_KEY=//p' .env | head -n 1)
  if [ "${#ak}" -ne 32 ]; then
    # Positions of characters that cannot be in a hex Access Key ID; the
    # character itself is shown only when it is punctuation (not secret).
    odd=$(python3 - "$ak" <<'PY'
import sys, string
v = sys.argv[1]
out = [f"{i+1}:{c if c in string.punctuation else 'letter' if c.isalpha() else 'other'}"
       for i, c in enumerate(v) if c not in "0123456789abcdef"]
print(", ".join(out) or "none (all hex)")
PY
)
    length_error "OMNI_S3_ACCESS_KEY has ${#ak} characters; an R2 Access Key ID has 32. Non-hex characters at positions: ${odd}."
  fi
  if [ "${#sk}" -ne 64 ]; then
    length_error "OMNI_S3_SECRET_KEY has ${#sk} characters; an R2 Secret Access Key has 64."
  fi
fi
sandbox_secret=$(sed -n 's/^OMNI_SANDBOX_SHARED_SECRET=//p' .env | head -n 1)
if [ "${#sandbox_secret}" -lt 32 ]; then
  length_error "OMNI_SANDBOX_SHARED_SECRET has ${#sandbox_secret} characters; the sandbox runner refuses every run below 32 (omni_prod/sandbox_service.py:52)."
fi
# OMNI_SECRET_KEY (founder 2026-10-20): preflight.py:38 requires >= 48, but its length on this worker is unknown, so it
# is DISCOVERED here first (name + length, a notice, never blocking). Once a deploy has shown it, it can join the
# blocking checks above without risking a deploy.
secret_key=$(sed -n 's/^OMNI_SECRET_KEY=//p' .env | head -n 1)
echo "::notice title=secret-lengths::OMNI_SECRET_KEY=${#secret_key} characters (preflight.py:38 requires >= 48; not blocking yet)"
unset ak sk sandbox_secret secret_key
if [ "$problems" -ne 0 ]; then
  echo "::error title=WORKER_ENV::fix each line above in the GitHub secret named in its title (a dedicated secret such as OMNI_REDIS_URL, otherwise WORKER_ENV), then run Deploy build worker again"
  exit 1
fi
