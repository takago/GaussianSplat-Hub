"""Shared Generator API v1 limits and image/parameter validation."""
import math
import unicodedata
import warnings
from PIL import Image

API_VERSION='gaussiansplat.generator.v1'
MAX_INPUT=32*1024**2
MAX_PIXELS=32_000_000
MAX_PENDING=16
MAX_JOBS=100
TERMINAL=('completed','failed','cancelled')
PHASES=('queued','preparing','loading','generating','encoding','registering')
MODELS={'idol':'object','unisharp':'scene','mock':'object','mock-scene':'scene'}
# Keep the original reference image service allowlist unchanged. The catalogue
# supports additional, independent HTTP services via their declared capabilities.
TEXT_MODELS={'gaussianart-static':'spz','gaussianart-animated':'glb',
             'gaussianart-circle-static':'spz','gaussianart-circle-animated':'glb'}
CIRCLE_MODELS=frozenset(('gaussianart-circle-static','gaussianart-circle-animated'))
CIRCLE_STYLES=('lotus','summoning','celestial','oriental','cyber','alchemy')
CATALOG_MODELS={**MODELS, **dict.fromkeys(TEXT_MODELS,'object')}
QUALITIES=('draft','standard','high','ultra')
QUALITY_BUDGETS=dict(zip(QUALITIES,(5000,20000,50000,100000)))
MAX_PROMPT_BYTES=8192
MAX_ART_RESULT=16*1024**2
MOCKS={'mock','mock-scene'}
ASSETS={'content':('model.spz',256*1024**2,'application/octet-stream'),
        'thumbnail':('thumbnail.png',8*1024**2,'image/png'),
        'camera':('model.cameras.json',4*1024**2,'application/json')}


def parameters(model,gaussians,seed,background,margin,projection):
    if model not in MODELS:raise ValueError('Unsupported model')
    if MODELS[model]=='scene':
        if projection not in ('perspective','panorama'):raise ValueError('Unsupported projection')
        return dict(projection=projection)
    if not (32768<=gaussians<=1048576 and gaussians%32==0 and 0<=seed<2**63 and background in ('auto','remove','keep') and math.isfinite(margin) and 0<=margin<=.40):
        raise ValueError('Invalid generation parameters')
    return dict(gaussians=gaussians,seed=seed,background=background,margin=margin)


def validate_image(path,params):
    if not 0<path.stat().st_size<=MAX_INPUT:raise ValueError('Invalid image size')
    with warnings.catch_warnings():
        warnings.simplefilter('error',Image.DecompressionBombWarning)
        with Image.open(path) as im:
            if im.format not in ('PNG','JPEG','WEBP') or im.width*im.height>MAX_PIXELS or min(im.size)<1 or getattr(im,'n_frames',1)!=1:
                raise ValueError('Expected single bounded PNG/JPEG/WebP image')
            im.verify()
        if params.get('projection')=='panorama':
            with Image.open(path) as im:
                w,h=im.size
                if im.getexif().get(274,1) in (5,6,7,8):w,h=h,w
                if w!=2*h:raise ValueError('ERP image must have 2:1 aspect ratio')


def model_info(model):
    fmt=TEXT_MODELS.get(model,'spz')
    info=dict(id=model,kind=CATALOG_MODELS[model],input='text' if model in TEXT_MODELS else 'image',
              format=fmt,mock=model in MOCKS,noncommercial=model=='unisharp')
    if fmt=='spz':info['spz_version']=4
    return info


def art_schema(model, *, llm=True):
    """Local description of the supported v0.1.3 contract, not JSON Schema."""
    if model not in TEXT_MODELS:raise ValueError('Unsupported text model')
    circle=model in CIRCLE_MODELS
    schema={
        'quality':{'type':'string','enum':list(QUALITIES),'default':'high' if circle else 'standard'},
        'seed':{'type':'integer','minimum':0,'maximum':2**63-1},
    }
    if circle:
        schema['seed']['default']=42
        schema.update(style={'type':'string','enum':list(CIRCLE_STYLES),'default':'lotus'},
                      text={'type':'string','required':True,'minLength':1,'maxLength':64},
                      center_text={'type':'string','minLength':1,'maxLength':64},
                      repeat={'type':'integer','minimum':1,'maximum':64})
    if llm:schema['prompt']={'type':'string','required':not circle,'maxBytes':MAX_PROMPT_BYTES}
    return schema


def checked_art_schema(model, metadata):
    """Accept the pinned contract (or legacy free models without metadata).

    Never return untrusted fields, URLs, defaults or executable descriptions.
    An absent prompt on a circle descriptor is a real capability restriction.
    """
    if metadata is None and model not in CIRCLE_MODELS:
        return art_schema(model)  # v0.1.0–v0.1.2 free-generation compatibility
    if not isinstance(metadata,dict):raise ValueError('Invalid GaussianArt parameter metadata')
    schema=art_schema(model,llm='prompt' in metadata or model not in CIRCLE_MODELS)
    if set(metadata)!=set(schema):raise ValueError('Incompatible GaussianArt parameters')
    for key,expected in schema.items():
        actual=metadata[key]
        if not isinstance(actual,dict) or set(actual)!=set(expected):raise ValueError('Invalid GaussianArt parameter descriptor')
        for attr,value in expected.items():
            got=actual[attr]
            if type(got) is not type(value):raise ValueError('Invalid GaussianArt parameter type')
            if attr=='enum':
                if not all(isinstance(v,str) for v in got) or len(got)!=len(value) or set(got)!=set(value):raise ValueError('Unsupported GaussianArt choices')
            elif got!=value:raise ValueError('Unsupported GaussianArt parameter limit')
    return schema


def _inscription(value):
    # Same text restrictions as upstream circular layout. Font/glyph fit remains
    # the generator's responsibility; no font or generation dependency here.
    if not isinstance(value,str) or not 1<=len(value)<=64 or not value.strip() or any(
            unicodedata.category(c)[0] in 'CM' or unicodedata.bidirectional(c) in ('R','AL','AN') for c in value):
        raise ValueError('Expected 1–64 visible inscription characters (simple LTR text)')
    return value


def art_job_parameters(model, *, prompt=None, quality=None, seed=None,
                       style=None, text=None, center_text=None, repeat=None):
    circle=model in CIRCLE_MODELS
    if model not in TEXT_MODELS:raise ValueError('Unsupported text model')
    if circle and prompt=='':prompt=None
    if prompt is not None and (not isinstance(prompt,str) or not prompt.strip() or len(prompt.encode('utf-8'))>MAX_PROMPT_BYTES or '\x00' in prompt):
        raise ValueError('Expected nonblank UTF-8 prompt (max 8192 bytes)')
    if not circle and prompt is None:raise ValueError('Prompt required')
    if quality is None:quality='high' if circle else 'standard'
    if quality not in QUALITIES:raise ValueError('Unsupported text generation quality')
    if seed is not None and (type(seed) is not int or not 0<=seed<2**63):raise ValueError('Invalid seed')
    result={'quality':quality}
    if prompt is not None:result['prompt']=prompt
    if seed is not None:result['seed']=seed
    if circle:
        style='lotus' if style is None else style
        if style not in CIRCLE_STYLES:raise ValueError('Unsupported circle style')
        result.update(style=style,text=_inscription(text))
        if center_text not in (None,''):result['center_text']=_inscription(center_text)
        if repeat is not None:
            if type(repeat) is not int or not 1<=repeat<=64:raise ValueError('Repeat must be 1–64 or automatic')
            result['repeat']=repeat
        result.setdefault('seed',42)
    elif any(v is not None for v in (style,text,center_text,repeat)):
        raise ValueError('Circle parameters require a circle model')
    return result


def text_parameters(prompt,quality,seed):
    """Compatibility wrapper for original free-generation validation."""
    return art_job_parameters('gaussianart-static',prompt=prompt,quality=quality,seed=seed)
