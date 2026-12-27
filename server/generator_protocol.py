"""Shared Generator API v1 limits and image/parameter validation."""
import math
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
TEXT_MODELS={'gaussianart-static':'spz','gaussianart-animated':'glb'}
CATALOG_MODELS={**MODELS, **dict.fromkeys(TEXT_MODELS,'object')}
QUALITIES=('draft','standard','high','ultra')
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


def text_parameters(prompt,quality,seed):
    # Catalogue-side conservative limits. Preserve the prompt exactly for retries.
    if not isinstance(prompt,str) or not prompt.strip() or len(prompt.encode('utf-8'))>MAX_PROMPT_BYTES or '\x00' in prompt:
        raise ValueError('Expected nonblank UTF-8 prompt (max 8192 bytes)')
    if quality not in QUALITIES:raise ValueError('Unsupported text generation quality')
    if seed is not None and not 0<=seed<2**63:raise ValueError('Invalid seed')
    result=dict(prompt=prompt,quality=quality)
    if seed is not None:result['seed']=seed
    return result
