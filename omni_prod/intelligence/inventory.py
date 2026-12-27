"""Canonical provider/model inventory (Wave A §3). The single typed source for
PROVIDER_MATRIX.json; the generated file is never edited by hand.

Each entry states facts about one model id and the evidence for its credential,
connection and verification states. Evidence is a real, openable record (a
GitHub Actions run id, a deployment id); the validator in `matrix.py` rejects
any state stronger than its evidence. Nothing here is a secret: only the NAMES
of environment variables appear.
"""
from __future__ import annotations

from dataclasses import dataclass, field

from ..model_discovery import DIRECT_IMAGE_MODELS
from ..providers.replicate_connection import DEFAULT_LICENSE as FLUX_PRO_LICENSE, TRAINING_USE_CAVEAT as FLUX_PRO_CAVEAT
from . import states as S


@dataclass(frozen=True)
class ProviderEvidence:
    ref: str            # openable record
    at: str             # UTC time of the observation
    commit: str         # deployed code that ran ('' when not applicable)
    observed: str       # exactly what it showed


# --- observations (names/status only) ---------------------------------------
DEPLOY_NOTICE = ProviderEvidence(
    'deploy-worker run 38083162363 (annotation "model catalog")', '2026-10-10T20:17Z', '67a0765',
    'all six catalog routes CONFIGURED on the worker; OPENAI_API_KEY and ANTHROPIC_API_KEY added from GitHub secrets')
# Law 2 (2026-11-26): the green re-run of the probe. The first one, run 37814803770 (2026-10-08, ff6b4f6), was red:
# gpt-6-luna and gpt-6.1-sol answered HTTP 429 "no credits remaining" and claude-sonnet-5-5 HTTP 400 "credit balance
# is too low" (tests/test_model_probe_runs.py reproduces both runs from their logs).
PROBE = ProviderEvidence(
    'model-probe run 42527017456 (annotations)', '2026-11-18T22:43Z', 'f299889',
    'all six catalog models answered OK and served the model asked for, in attempt 1 (2026-11-08) and attempt 2 '
    '(2026-11-18): gemini-3.1-flash-lite, gemini-3.5-flash-lite, gemini-3.8-flash, gpt-6-luna, gpt-6.1-sol, '
    'claude-sonnet-5-5')
LEDGER = ProviderEvidence(
    'postdeploy-checks economics run 38083624196 (annotation "economics by model")', '2026-10-10T20:24Z', '67a0765',
    'attempt ledger: gemini-3.8-flash 36 ok / 88 calls; gemini-3.1-flash-lite 115 ok / 117; gemini-3.5-flash-lite '
    '2 ok / 2; gpt-6-luna 0 ok / 18; gpt-6.1-sol 0 ok / 10; claude-sonnet-5-5 0 ok / 10')
# The same annotation as structured data: successful calls per provider model
# id in the attempt ledger. Execution evidence counts only where this is > 0.
LEDGER_OK_CALLS = {'gemini-3.8-flash': 36, 'gemini-3.1-flash-lite': 115, 'gemini-3.5-flash-lite': 2,
                   'gpt-6-luna': 0, 'gpt-6.1-sol': 0, 'claude-sonnet-5-5': 0}
# 2026-10-20: the first ledger observation with gpt-6-luna answering. Kept separate from LEDGER (a different
# annotation of a different run); the validator counts successful calls from both.
PAID_20261020 = ProviderEvidence(
    'postdeploy-checks inspect-build run 39378559811 (annotation "attempts") of paid run 39377332673',
    '2026-10-20T05:54Z', '4d488b4',
    'build bld_65ee693e356847d89ab50300415d6861: gpt-6-luna 6 ok / 10 provider calls (architecture 1/1, review 4/4, '
    'narrow pre-flight repair 1/1; codegen 0/1 and full repair 0/3: the model returned invalid JSON, '
    'finish_reason=stop, 22-38k characters); gemini-3.1-flash-lite 4 ok / 4 (codegen 1, repair 3)')
PAID_20261020_OK_CALLS = {'gpt-6-luna': 6, 'gemini-3.1-flash-lite': 4}
OPENAI_MODEL_PAGE = 'https://developers.openai.com/api/docs/models/gpt-6-luna (read 2026-10-20)'
GOLDEN = ProviderEvidence(
    'postdeploy-checks run 37961193099', '2026-10-09T16:43Z', '039574f',
    'paid golden build READY: discovery -> approval -> model-built product -> preview')
REPLICATE_ACCOUNT = ProviderEvidence(
    'Vercel Preview deployment p40n0qijl, GET /api/v28/providers/replicate/check', '2026-10-06', '',
    'authenticated account check connection_verified=true; no prediction was ever submitted')
VERCEL_ENV_NAMES = ProviderEvidence(
    'Vercel project 148aiv28 environment variable names (read 2026-10-11, values not read)', '2026-10-11', '',
    'REPLICATE_API_TOKEN present (Preview, sensitive); no LLM provider key on Vercel')

LANG_HE_EN = ('he', 'en')


@dataclass(frozen=True)
class ModelEntry:
    provider_key: str
    model_key: str                  # 148AI route name (catalog `name`) or candidate key
    provider_model_id: str          # exactly what the API takes
    id_source: str                  # where the id was verified
    model_family: str
    provider_type: str              # llm | image | video | audio | music | embedding | 3d
    capability_types: tuple[str, ...]
    intended_task_types: tuple[str, ...]
    execution_adapter: str
    adapter_implementation_path: str
    supported_modalities: tuple[str, ...]
    supported_languages: tuple[str, ...]
    context_window: int | None
    maximum_output_tokens: int | None
    supports_tool_calls: bool
    supports_structured_output: bool
    supports_streaming: bool
    supports_reasoning: bool
    supports_vision: bool
    supports_function_calling: bool
    credential_reference_names: tuple[str, ...]
    credential_scope: str           # where the key lives: worker | vercel-preview | none
    credential_state: str
    connection_state: str
    verification_state: str
    evidence: tuple[ProviderEvidence, ...]
    commercial_usage_constraints: str
    security_constraints: str
    known_limitations: str
    fallback_eligibility: str       # primary | escalation | review-only | none
    in_catalog: bool = False        # present in infra/worker-host/model-catalog.json
    health_note: str = ''           # last observed provider answer that blocks it

    @property
    def last_verified_at(self) -> str | None:
        return max((e.at for e in self.evidence), default=None)


_GEM_COMMERCIAL = 'Gemini API paid tier: outputs usable commercially; paid-tier prompts not used to improve products'
_NO_SECRETS = 'secret references only; customer screenshots never sent to third-party AI; prompts carry no secrets'


def _llm(provider, key, model_id, family, *, quality_tasks, key_env, cred, conn, ver, ev, limits, fallback, ctx,
         max_out, reasoning=True, vision=True, in_catalog=True, health_note='', commercial=_GEM_COMMERCIAL,
         id_source='', adapter='routed_gateway (OpenAI-compatible chat)', adapter_path='omni_prod/routed_gateway.py, omni_prod/model_gateway.py',
         scope='worker', streaming=False):
    return ModelEntry(
        provider_key=provider, model_key=key, provider_model_id=model_id,
        id_source=id_source or ('model-probe 42527017456 served_model' if conn == S.CONNECTION_TESTED else 'provider docs'),
        model_family=family, provider_type='llm', capability_types=('text.generate', 'json.structured'),
        intended_task_types=quality_tasks, execution_adapter=adapter, adapter_implementation_path=adapter_path,
        supported_modalities=('text', 'image') if vision else ('text',), supported_languages=LANG_HE_EN,
        context_window=ctx, maximum_output_tokens=max_out, supports_tool_calls=False,
        supports_structured_output=True, supports_streaming=streaming, supports_reasoning=reasoning,
        supports_vision=vision, supports_function_calling=False, credential_reference_names=(key_env,) if key_env else (),
        credential_scope=scope, credential_state=cred, connection_state=conn, verification_state=ver, evidence=ev,
        commercial_usage_constraints=commercial, security_constraints=_NO_SECRETS, known_limitations=limits,
        fallback_eligibility=fallback, in_catalog=in_catalog, health_note=health_note)


# Tool/function calling and streaming are capabilities of the provider APIs,
# but the 148AI adapter does not use them: reported as what 148AI can use.
INVENTORY: tuple[ModelEntry, ...] = (
    # ------------------------------------------------------------ Gemini (worker)
    _llm('gemini', 'gemini-3-8-flash', 'gemini-3.8-flash', 'Gemini Flash',
         quality_tasks=('architecture', 'codegen', 'repair', 'modification', 'review'), key_env='GEMINI_API_KEY',
         cred=S.CREDENTIAL_PRESENT, conn=S.CONNECTION_TESTED, ver=S.REAL_EXECUTION_VERIFIED,
         ev=(DEPLOY_NOTICE, PROBE, LEDGER, GOLDEN), ctx=1_000_000, max_out=65_536,
         limits='41% call success in the ledger (timeouts, truncated JSON before reasoning_effort=low); price doubles 2027-01-01',
         fallback='primary'),
    _llm('gemini', 'gemini-3-1-flash-lite', 'gemini-3.1-flash-lite', 'Gemini Flash-Lite',
         quality_tasks=('general', 'classification', 'conversation', 'intake_extraction'), key_env='GEMINI_API_KEY',
         cred=S.CREDENTIAL_PRESENT, conn=S.CONNECTION_TESTED, ver=S.REAL_EXECUTION_VERIFIED,
         ev=(DEPLOY_NOTICE, PROBE, LEDGER), ctx=1_000_000, max_out=8192,
         limits='retires 2027-05-07 (successor gemini-3.5-flash-lite); below the 85 floor for code',
         fallback='escalation'),
    _llm('gemini', 'gemini-3-5-flash-lite', 'gemini-3.5-flash-lite', 'Gemini Flash-Lite',
         quality_tasks=('general', 'classification', 'conversation', 'intake_extraction'), key_env='GEMINI_API_KEY',
         cred=S.CREDENTIAL_PRESENT, conn=S.CONNECTION_TESTED, ver=S.REAL_EXECUTION_VERIFIED,
         ev=(DEPLOY_NOTICE, PROBE, LEDGER), ctx=1_000_000, max_out=8192,
         limits='only 2 real calls in the ledger: too few to measure quality; Hebrew intake quality unmeasured',
         fallback='escalation'),
    # ------------------------------------------------------------ OpenAI (worker)
    _llm('openai', 'openai-gpt-6-luna', 'gpt-6-luna', 'GPT Luna',
         quality_tasks=('general', 'conversation', 'intake_extraction', 'architecture', 'review'),
         key_env='OPENAI_API_KEY', cred=S.CREDENTIAL_PRESENT, conn=S.CONNECTION_TESTED, ver=S.REAL_EXECUTION_VERIFIED,
         ev=(DEPLOY_NOTICE, PROBE, LEDGER, PAID_20261020),
         ctx=1_050_000, max_out=128_000,
         limits=('never used for codegen/repair/modification (task_policy.CODE_WRITING_DENY): 4 of 4 large code '
                 'answers were invalid JSON in paid run 39377332673; small answers 6 of 6 correct. Context and output '
                 'limits from ' + OPENAI_MODEL_PAGE + '; the catalog still caps one call at 16384 output tokens'),
         fallback='escalation',
         commercial='OpenAI API terms: customer owns outputs; API data not used for training by default',
         adapter='routed_gateway (OpenAI reasoning dialect)'),
    _llm('openai', 'openai-gpt-6-1-sol', 'gpt-6.1-sol', 'GPT Sol',
         quality_tasks=('architecture', 'codegen', 'repair', 'review', 'security_review'), key_env='OPENAI_API_KEY',
         cred=S.CREDENTIAL_PRESENT, conn=S.CONNECTION_TESTED, ver=S.UNVERIFIED, ev=(DEPLOY_NOTICE, PROBE, LEDGER),
         ctx=None, max_out=16384, fallback='review-only',
         # 2026-11-26: the October "no credits remaining" (HTTP 429) is not the last answer any more; PROBE answered OK
         limits='answered the model probe on 2026-11-08 and 2026-11-18 (PROBE); no successful call in a build yet '
                '(0 ok / 10 in the ledger, LEDGER 2026-10-10)',
         commercial='OpenAI API terms: customer owns outputs; API data not used for training by default',
         adapter='routed_gateway (OpenAI reasoning dialect)'),
    # --------------------------------------------------------- Anthropic (worker)
    _llm('anthropic', 'anthropic-claude-sonnet-5-5', 'claude-sonnet-5-5', 'Claude Sonnet',
         quality_tasks=('architecture', 'codegen', 'repair', 'review', 'security_review'), key_env='ANTHROPIC_API_KEY',
         cred=S.CREDENTIAL_PRESENT, conn=S.CONNECTION_TESTED, ver=S.UNVERIFIED, ev=(DEPLOY_NOTICE, PROBE, LEDGER),
         ctx=None, max_out=16384, fallback='review-only',
         # 2026-11-26: the October "credit balance too low" (HTTP 400) is not the last answer any more; PROBE answered OK
         limits='answered the model probe on 2026-11-08 and 2026-11-18 (PROBE); no successful call in a build yet '
                '(0 ok / 10 in the ledger, LEDGER 2026-10-10)',
         commercial='Anthropic commercial terms: customer owns outputs; no training on API data by default',
         adapter='routed_gateway (Anthropic Messages API)', id_source='Anthropic published model string'),
    # ------------------------------------------------- candidates (not in catalog)
    _llm('gemini', 'gemini-2-5-flash-lite', 'gemini-2.5-flash-lite', 'Gemini Flash-Lite',
         quality_tasks=('conversation', 'intake_extraction'), key_env='GEMINI_API_KEY', cred=S.CREDENTIAL_PRESENT,
         conn=S.NOT_CONNECTED, ver=S.UNVERIFIED, ev=(DEPLOY_NOTICE,), ctx=1_000_000, max_out=8192, in_catalog=False,
         limits='Google limits 2.5 access to projects that used it before: availability for this project unknown until probed',
         fallback='none', id_source='Gemini deprecations page (2026-10-11)'),
    _llm('anthropic', 'anthropic-claude-haiku-5-5', 'claude-haiku-5-5', 'Claude Haiku',
         quality_tasks=('conversation', 'intake_extraction'), key_env='ANTHROPIC_API_KEY', cred=S.CREDENTIAL_PRESENT,
         conn=S.NOT_CONNECTED, ver=S.UNVERIFIED, ev=(DEPLOY_NOTICE,), ctx=None, max_out=None, in_catalog=False,
         limits='not in the catalog; same account as Sonnet (which answered the model probe in November)', fallback='none',
         commercial='Anthropic commercial terms', adapter='routed_gateway (Anthropic Messages API)',
         id_source='Anthropic published model string'),
    _llm('gemini', 'gemini-3-1-pro-preview', 'gemini-3.1-pro-preview', 'Gemini Pro',
         quality_tasks=('architecture', 'security_review'), key_env='GEMINI_API_KEY', cred=S.CREDENTIAL_PRESENT,
         conn=S.NOT_CONNECTED, ver=S.UNVERIFIED, ev=(DEPLOY_NOTICE,), ctx=None, max_out=None, in_catalog=False,
         limits='preview model; no free tier', fallback='none', id_source='Gemini pricing page (2026-10-11)'),
    # ------------------------------------------------------------------- media
    ModelEntry('replicate', 'replicate-flux-1-1-pro', 'black-forest-labs/flux-1.1-pro', 'Replicate official model',
               'FLUX', 'image', ('media.image.generate',), ('image_asset',), 'image_provider (Replicate predictions)',
               'omni_prod/providers/image_provider.py, omni_prod/providers/replicate_connection.py',
               ('text', 'image'), LANG_HE_EN, None, None, False, False, False, False, False, False,
               ('REPLICATE_API_TOKEN',), 'vercel-preview', S.CREDENTIAL_PRESENT, S.CONNECTION_TESTED, S.UNVERIFIED,
               (VERCEL_ENV_NAMES, REPLICATE_ACCOUNT), FLUX_PRO_LICENSE,
               _NO_SECRETS, 'no image ever generated; the worker has no OMNI_IMAGE_PROVIDER_* configuration; ' + FLUX_PRO_CAVEAT,
               'none'),
    *(ModelEntry('gemini', model.replace('.', '-'), model, 'Direct Google image adapter allowlist',
                 'Nano Banana', 'image', ('media.image.generate',), ('image_asset',),
                 'Google generateContent (direct image)', 'omni_prod/providers/google_image.py',
                 ('text', 'image'), LANG_HE_EN, None, 8192, False, False, False, False, False, False,
                 ('GEMINI_API_KEY',), 'worker', S.CREDENTIAL_PRESENT, S.NOT_CONNECTED, S.UNVERIFIED,
                 (DEPLOY_NOTICE,), _GEM_COMMERCIAL, _NO_SECRETS,
                 'Requires explicit model, price ceiling and source. Live generation and billing unverified.',
                 'none') for model in DIRECT_IMAGE_MODELS),
    ModelEntry('gemini', 'gemini-omni-1-1-flash', 'gemini-omni-1.1-flash', 'Gemini deprecations page (2026-10-11)',
               'Gemini Omni', 'video', ('media.video.generate',), ('video_asset',), 'none (adapter not written)', '',
               ('text', 'image', 'video'), LANG_HE_EN, None, None, False, False, False, False, True, False,
               ('GEMINI_API_KEY',), 'worker', S.CREDENTIAL_PRESENT, S.NOT_CONNECTED, S.UNVERIFIED, (DEPLOY_NOTICE,),
               _GEM_COMMERCIAL, _NO_SECRETS, 'no adapter; long-running jobs need polling + artifact storage', 'none'),
    ModelEntry('gemini', 'gemini-omni-1-2-flash', 'gemini-omni-1.2-flash', 'Google cookbook Get_started_Omni.ipynb (read 2026-12-22)',
               'Gemini Omni', 'video', ('media.video.generate',), ('video_asset',), 'Google interactions (direct video)',
               'omni_prod/providers/google_video.py', ('text', 'image', 'video'), LANG_HE_EN, None, None, False, False, False, False, True, False,
               ('GEMINI_API_KEY',), 'worker', S.CREDENTIAL_PRESENT, S.NOT_CONNECTED, S.UNVERIFIED, (DEPLOY_NOTICE,),
               _GEM_COMMERCIAL, _NO_SECRETS, 'called live only by the owner\'s sample runs (2026-12-22, scripts/google_video_sample.py), never by a build; the price per second comes from third-party pages only '
               '(providers/google_video.PRICES, verified=False); off unless OMNI_GAME_VIDEO=owner (the worker\'s write-env.sh writes it)', 'none'),
    ModelEntry('venice', 'venice-minimax-h3-max-turbo-i2v', 'minimax-h3-max-turbo-image-to-video', 'docs.venice.ai/models/minimax-h3-max-turbo (read 2026-12-27)',
               'MiniMax H3', 'video', ('media.video.generate',), ('video_asset',), 'Venice video queue',
               'omni_prod/providers/venice_video.py', ('text', 'image', 'video'), LANG_HE_EN, None, None, False, False, False, False, True, False,
               ('VENICE_API_KEY1',), 'worker', S.CREDENTIAL_PRESENT, S.NOT_CONNECTED, S.UNVERIFIED, (DEPLOY_NOTICE,),
               'commercial use not reviewed', _NO_SECRETS, 'never called live; a trial on the characters of a game for the owner only (2026-12-27), off unless '
               'OMNI_MEDIA_PROVIDER_VIDEO=venice_video; priced per request by POST /video/quote', 'none'),
    ModelEntry('gemini', 'gemini-3-8-flash-lite-tts', 'gemini-3.8-flash-lite-tts', 'Gemini deprecations page (2026-10-11)',
               'Gemini TTS', 'audio', ('media.speech.generate',), ('voice_asset',), 'none (adapter not written)', '',
               ('text', 'audio'), LANG_HE_EN, None, None, False, False, False, False, False, False,
               ('GEMINI_API_KEY',), 'worker', S.CREDENTIAL_PRESENT, S.NOT_CONNECTED, S.UNVERIFIED, (DEPLOY_NOTICE,),
               _GEM_COMMERCIAL, _NO_SECRETS, 'no adapter; Hebrew voice quality unmeasured', 'none'),
    ModelEntry('gemini', 'lyria-3-5', 'lyria-3.5', 'Gemini pricing page (2026-10-11)', 'Lyria', 'music',
               ('media.music.generate',), ('music_asset',), 'none (adapter not written)', '', ('text', 'audio'),
               LANG_HE_EN, None, None, False, False, False, False, False, False, ('GEMINI_API_KEY',), 'worker',
               S.CREDENTIAL_PRESENT, S.NOT_CONNECTED, S.UNVERIFIED, (DEPLOY_NOTICE,),
               'commercial music licence terms NOT yet reviewed: blocked until founder review', _NO_SECRETS,
               'no adapter; licence unreviewed', 'none'),
    ModelEntry('gemini', 'lyria-4', 'lyria-4', 'Google cookbook Get_started_Lyria.ipynb (read 2026-12-22)', 'Lyria', 'music',
               ('media.music.generate',), ('music_asset',), 'Google interactions (direct music)', 'omni_prod/providers/google_music.py', ('text', 'audio'),
               LANG_HE_EN, None, None, False, False, False, False, False, False, ('GEMINI_API_KEY',), 'worker',
               S.CREDENTIAL_PRESENT, S.NOT_CONNECTED, S.UNVERIFIED, (DEPLOY_NOTICE,),
               'commercial music licence terms NOT yet reviewed: blocked until founder review', _NO_SECRETS,
               "never called live; $0.10 a piece stands in Google's notebook, the price page was not read (providers/google_music.PRICES, verified=False); "
               'off unless OMNI_GAME_MUSIC=owner, and then refused until OMNI_GOOGLE_MUSIC_COMMERCIAL_USE=true', 'none'),
)

# Code paths that can route model calls but are not part of the governed
# catalog. Reported in the matrix so they are visible; none may take customer work.
LEGACY_ROUTES = (
    {'route': 'OMNI_LOCAL_MODEL_URL (local primary)', 'path': 'omni_prod/model_runtime_config.py',
     'state': 'NOT_CONNECTED', 'note': 'DEV_ONLY; docker-compose.production.yml (legacy) still requires it; unset on the worker'},
    {'route': 'OMNI_EXTERNAL_MODELS_JSON (legacy fallback list)', 'path': 'omni_prod/model_runtime_config.py',
     'state': 'NOT_CONNECTED', 'note': 'carries raw api_key inside JSON; superseded by the catalog; deprecated'},
    {'route': 'providers/llm_provider.LLMCapabilityProvider', 'path': 'omni_prod/providers/llm_provider.py',
     'state': 'NOT_CONNECTED', 'note': 'no production caller'},
    {'route': 'providers/http_media_provider', 'path': 'omni_prod/providers/http_media_provider.py',
     'state': 'NOT_CONNECTED', 'note': 'no production caller'},
    {'route': 'media_gateway.HTTPMediaGateway (OMNI_MEDIA_BASE_URL)', 'path': 'omni_prod/media_gateway.py',
     'state': 'NOT_CONNECTED', 'note': 'used only by media_branding; no endpoint configured'},
)

# Capability needs with no provider at all.
GAPS = (
    {'capability': '3d.generate', 'state': 'NOT_CONNECTED',
     'note': 'no 3D model in the Google/OpenAI catalogs read 2026-10-11; Replicate models vary by licence: founder decision'},
    {'capability': 'media.sfx.generate', 'state': 'NOT_CONNECTED', 'note': 'no provider selected'},
    {'capability': 'media.music.generate', 'state': 'NOT_CONNECTED',
     'note': 'adapter written (providers/google_music.py) for games of the owner\'s account (owner decision 2026-12-22), off by default (OMNI_GAME_MUSIC); '
             'nothing was ever generated, the price is unverified and the licence unreviewed; a song for websites or as a product stays in the warehouse (137/153)'},
    {'capability': 'media.video.generate', 'state': 'NOT_CONNECTED',
     'note': 'adapter written (providers/google_video.py) for games of the owner\'s account (owner decision 2026-12-22), off by default '
             'in code (OMNI_GAME_VIDEO; the worker\'s write-env.sh writes `owner`); clips were generated in the owner\'s sample runs only (2026-12-22), none yet in a build, and the price is unverified; '
             'video for websites stays in the warehouse (137/153)'},
    {'capability': 'review.independent_provider', 'state': 'BLOCKED',
     'note': 'needs a second provider with credit (OpenAI or Anthropic); same-model review is not independent'},
)


# Direct-provider enrollment requested on 2026-11-18. Metadata is derived from
# the reviewed catalog; no deploy, key-presence or execution evidence is implied.
def _pending_direct_routes():
    import json
    from pathlib import Path

    catalog = json.loads((Path(__file__).resolve().parents[2] /
                          'infra/worker-host/model-catalog.json').read_text(encoding='utf-8'))
    entries = {entry.model_key: entry for entry in INVENTORY}
    for row in catalog:
        if row.get('_activation_status') != 'PENDING_LIVE_VERIFICATION':
            continue
        entries[row['name']] = _llm(
            row['provider'], row['name'], row['model'], row['model'],
            quality_tasks=(), key_env=row['api_key_env'], cred=S.CREDENTIAL_UNKNOWN,
            conn=S.NOT_CONNECTED, ver=S.UNVERIFIED, ev=(), ctx=None,
            max_out=row['max_output_tokens'], fallback='none', in_catalog=True,
            limits='Disabled; account access, generation, billing and task quality unverified',
            commercial='Existing direct-provider paid API policy; account access unverified',
            id_source=row['_price_source'],
            adapter='routed_gateway (' + row['api'] + ')', streaming=row.get('stream') is True)
    return tuple(entries.values())


INVENTORY = _pending_direct_routes()
