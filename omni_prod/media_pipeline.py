from __future__ import annotations
import re
from dataclasses import dataclass,asdict
from enum import Enum
from decimal import Decimal
import json, re

class AssetKind(str,Enum):
    IMAGE='image'; ICON='icon'; AUDIO='audio'; MUSIC='music'; VOICE='voice'; VIDEO='video'; MODEL3D='model3d'; TEXTURE='texture'

@dataclass(frozen=True)
class AssetRequest:
    id:str; kind:AssetKind; purpose:str; prompt:str; required:bool=True
    def to_dict(self):
        d=asdict(self); d['kind']=self.kind.value; return d

@dataclass(frozen=True)
class CreativePlan:
    requests:tuple[AssetRequest,...]
    accessibility:dict
    rights_policy:dict
    def to_dict(self): return {'requests':[r.to_dict() for r in self.requests],'accessibility':self.accessibility,'rights_policy':self.rights_policy}

# Founder decision 2026-10-07 #28: generated visual assets are requested only
# when the product asks for them. A plain SaaS/internal tool gets no image
# request at all (build evidence reports NOT_REQUIRED); bare "image"/"photo"
# are not triggers because they usually mean user uploads, not generation.
_ICON_TERMS = ('logo', 'app icon', 'favicon', 'brand identity', 'branding', 'mascot',
               'לוגו', 'סמליל', 'אייקון', 'מיתוג')
_HERO_TERMS = ('hero image', 'hero visual', 'hero banner', 'hero section image', 'illustration', 'banner',
               'poster', 'artwork', 'key art', 'cover image', 'cover art', 'generated image', 'ai image',
               'ai-generated image', 'imagery', 'איור', 'באנר', 'פוסטר', 'תמונה ראשית', 'תמונת הירו')


_CONTENT_SITE = 'Product kind: CONTENT-ONLY website'
_NO_PICTURES = re.compile(r'(?:בלי|ללא|אין)\s+(?:אף\s+)?(?:תמונות|תמונה|צילומים)|no (?:images|pictures|photos)|without '
                          r'(?:images|pictures|photos)', re.I)


def default_hero(prompt: str) -> bool:
    """A content site whose customer placed no photo and did not refuse pictures gets one generated main image."""
    text = prompt or ''
    return (_CONTENT_SITE in text and '148ai-asset://upload/' not in text
            and not _NO_PICTURES.search(text.split('--- Approved project brief')[0]))


# The default hero's own instruction (DECISIONS 5). The capability planner tells the default hero apart by it, because
# its subject comes from the approved brief's business line (capability_planner._image_subject; the owner, 2026-11-26).
DEFAULT_HERO_PROMPT = ('Create a premium original hero visual of this business, with no copyrighted logos, characters '
                       'or people.')


def is_default_hero(asset) -> bool:
    """True for the default main image of a content site (DECISIONS 5), and only for it."""
    return asset.kind == AssetKind.IMAGE and str(asset.prompt).endswith(DEFAULT_HERO_PROMPT)


# The owner, 2026-11-30 (a bakery that never asked for a voice was told "הקראה קולית עדיין לא זמין אצלנו"): the old test was a
# substring match on 'קול' and 'voice', so "קולינרי", "קולקציה", "אקולוגי" and "invoice" each planned a narration. A word is
# matched whole (with a Hebrew one-letter prefix), and the Hebrew word for a voice stands only as a voice.
_WANTS_VOICE = re.compile(r'(?<![\w\u0590-\u05ff])(?:voices?(?:[ -]?overs?)?|narrat(?:ion|ions|or|ors)'
                          r'|[הובלמכש]{0,2}קריינ(?:ות|ים|ית|י|ו|ם)?'
                          r'|[הובלמכש]{0,2}קול(?:ות|ית|י|יים|ו|ם|ן|ה)?)(?![\w\u0590-\u05ff])')


CREATIVE_README='# 148AI Creative Assets\nThis manifest is a generation contract. Files are materialized only by configured media providers. Never mark planned assets as generated.\n'
_CREATIVE_FILES=('148ai-asset-manifest.json','omni-asset-manifest.json','README.md')


def _platform_written(name,content)->bool:
    if name=='README.md': return content==CREATIVE_README
    try: data=json.loads(content)
    except (TypeError,ValueError): return False
    return isinstance(data,dict) and {'schema_version','requests','rights_policy'}<=set(data)


def move_creative_records(repository:dict)->dict:
    """A version stored before 2026-12-25 holds the records under assets/, where its own tests request every file: the
    records this platform wrote are moved to docs/creative/. A file of the person's own, at either path, is never changed."""
    moved=dict(repository)
    for name in _CREATIVE_FILES:
        old='assets/'+name
        if old not in moved or not _platform_written(name,moved[old]): continue
        for new in ('docs/creative/'+name,'docs/creative/stored-'+name):
            if moved.get(new,moved[old])==moved[old]:
                moved[new]=moved.pop(old)
                break
    return moved


class CreativeDirector:
    """Plans multimodal assets without pretending generation occurred.

    Generation providers can consume this manifest. The plan always includes
    rights/accessibility constraints so generated products remain reviewable.
    """
    def plan(self,prompt:str,*,targets:tuple[str,...]=('web',),full_prompt:str|None=None)->CreativePlan:
        # `full_prompt`: the prompt WITH its approved brief. The contract reads the customer's own words only (`prompt`),
        # but D5 is decided by the brief's content-site line -- found 2026-11-22: without it D5 never fired in
        # production (32 builds since 11-17, every one media.image.generate NOT_REQUIRED). Claude's bug.
        text=' '.join(prompt.split())
        low=text.lower(); req=[]
        def add(kind,purpose,suffix,required=True):
            req.append(AssetRequest(f'asset-{len(req)+1:03d}',kind,purpose,f'{text}. {suffix}',required))
        from .intake.families import is_3d_request, is_game_request
        game = is_game_request(prompt) or is_3d_request(prompt) or 'game3d' in targets
        # the customer's own words decide an icon: the approved brief's "Logo: a text logo ..." line is a TEXT logo,
        # not a request to generate a picture (found 2026-11-17: every approved brief asked for an icon from it)
        said = ' '.join(prompt.split('--- Approved project brief')[0].split()).lower()
        # 2026-11-30 (bld_0e1609ea): "אייקון טבעוני" is a badge, drawn as an inline SVG with its label (badge_icons); only
        # the PRODUCT's own icon, a logo or a brand word asks the image generator for a picture
        from .badge_icons import logo_asked
        wants_icon = logo_asked(prompt)        # the owner: "אייקון" is the logo kit's app icon, never a generated picture
        wants_hero = any(t in low for t in _HERO_TERMS)
        # The owner's 2D phone game "שליח הכוכבים" (2026-12-20) was planned as a 3D game: a 3D model, a texture set and generated sound
        # effects, none of them priced, so the summary said "3D elements" and "sound effects" cannot be built; and a REQUIRED icon nothing
        # describes, so the summary said "לא קיבלנו תיאור לתמונה" about a picture nobody asked for. A game whose customer does not ask for
        # 3D is built on one page by the game kit: it draws in 2D, SYNTHESIZES its sound effects and music in the page with its own mute
        # button (game_free/studio.js g.sound) and makes its own pictures. It asks for none of these; its icon is required only when the
        # customer's words ask for one. A 3D game keeps its plan as it was.
        from .intake.families import plans_3d
        three_d = plans_3d(prompt.split('--- Approved project brief')[0])      # a 2D statement, a negation or a 3D effect is no 3D game
        if wants_icon or game:
            add(AssetKind.ICON,'product icon','Create a distinctive accessible app icon; no third-party trademarks.',wants_icon or three_d)
        if wants_hero or game:
            add(AssetKind.IMAGE,'hero/brand visual','Create a premium original hero visual with no copyrighted logos or characters.',wants_hero)
        elif default_hero(full_prompt if full_prompt is not None else prompt):
            # DECISIONS 5 (the owner, 2026-11-17): a content site with no picture at all looked "like an office
            # intranet" to the brand reviewer -- one main image is generated by default, said in the plan (and so in
            # the price), unless the customer placed a photo of their own or said "no pictures". Optional: a failed
            # generation never fails the build.
            add(AssetKind.IMAGE,'hero/brand visual',DEFAULT_HERO_PROMPT,False)
        from .a4 import GALLERY_PURPOSE, gallery_asked
        if gallery_asked(prompt):
            # "גלריה של 6 תמונות": the gallery is its own request, its own count (a4.pictures), apart from the hero
            add(AssetKind.IMAGE,GALLERY_PURPOSE,'Create original, varied pictures for the gallery section, each of a different subject.')
        if game and three_d:
            add(AssetKind.MODEL3D,'primary 3D environment','Create an original optimized 3D environment with LOD-ready topology.')
            add(AssetKind.TEXTURE,'PBR material set','Create original PBR texture specifications suitable for realtime rendering.')
            add(AssetKind.AUDIO,'gameplay SFX','Create original gameplay sound effects with clear licensing metadata.')
            add(AssetKind.MUSIC,'adaptive soundtrack','Create original loopable adaptive music; no imitation of living artists.',False)
        if any(t in low for t in ('video','reel','movie','סרט','וידאו')):
            add(AssetKind.VIDEO,'video sequence','Create an original shot plan/video asset with captions and safe-area variants.')
        if _WANTS_VOICE.search(low):
            add(AssetKind.VOICE,'voice/narration','Generate neutral synthetic narration; never impersonate a real person without authorization.')
        return CreativePlan(tuple(req),{'alt_text_required':True,'captions_for_video':True,'transcripts_for_voice':True},
            {'original_or_licensed_only':True,'trademark_review':True,'music_rights_review':True,'real_person_consent_required':True})

    @staticmethod
    def _export_safe(value):
        sensitive=('secret','token','api_key','apikey','authorization','password','credential')
        if isinstance(value,dict):
            return {str(k): ('[REDACTED]' if any(x in str(k).lower() for x in sensitive)
                             else CreativeDirector._export_safe(v)) for k,v in value.items()}
        if isinstance(value,(list,tuple)):
            return [CreativeDirector._export_safe(v) for v in value]
        if isinstance(value,Decimal):
            return str(value)
        return value

    def repository_files(
        self, plan:CreativePlan, *, capability_evidence:dict|None=None,
        materialized_evidence:list[dict]|tuple[dict,...]|None=None,
    )->dict[str,str]:
        data=plan.to_dict()
        data['schema_version']=2
        materialized=[]
        if materialized_evidence is not None:
            source_rows=list(materialized_evidence)
        elif capability_evidence is not None:
            usage_by_req={str(u.get('requirement_id')):u for u in capability_evidence.get('usage',())}
            source_rows=[]
            for row in capability_evidence.get('requirements',()):
                if row.get('status')!='VERIFIED' or not row.get('artifact_key'):
                    continue
                item=dict(row)
                usage=usage_by_req.get(str(row.get('requirement_id')), {})
                for key in ('estimated_cost_usd','maximum_cost_usd','actual_cost_usd'):
                    if key in usage:
                        item[key]=usage.get(key)
                if usage.get('pricing_version') and not item.get('pricing_version'):
                    item['pricing_version']=usage['pricing_version']
                usage_evidence=dict(usage.get('evidence') or {})
                if usage_evidence and not item.get('provenance'):
                    item['provenance']=dict(usage_evidence.get('provenance') or usage_evidence)
                verification=dict(item.get('verification') or {})
                # Normalize the most useful integrity fields to the row while
                # preserving the full verification evidence as an additive field.
                for key in ('sha256','size_bytes'):
                    if key not in item and key in verification:
                        item[key]=verification[key]
                if 'provider' not in item and item.get('selected_provider'):
                    item['provider']=item.get('selected_provider')
                source_rows.append(item)
        else:
            source_rows=[]

        for raw in source_rows:
            item=dict(raw)
            actual=item.get('actual_cost_usd')
            item['cost_truth']='ACTUAL' if actual is not None else 'ESTIMATE_ONLY'
            materialized.append(self._export_safe(item))
        data['materialized']=materialized
        if capability_evidence is not None:
            data['capability_materializations']=materialized
            data['materialization_truth']='VERIFIED_ONLY'
        manifest=json.dumps(self._export_safe(data),ensure_ascii=False,indent=2)
        return {
            # never under assets/: these are added after the build's checks, and a site's own test requests every file there
            'docs/creative/148ai-asset-manifest.json':manifest,
            'docs/creative/omni-asset-manifest.json':manifest, # compatibility alias
            'docs/creative/README.md':CREATIVE_README,
            'docs/CREATIVE_RIGHTS.md':'# Creative rights gate\nOnly original, licensed, public-domain, or otherwise authorized assets may ship. Trademark, likeness, music and dataset rights require review.\n',
        }
