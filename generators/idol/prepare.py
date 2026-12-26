"""Bounded local image preparation; no remote image URLs."""
from pathlib import Path
import warnings
import numpy as np
from PIL import Image, ImageOps

MAX_IMAGE_BYTES = 32*1024**2
MAX_PIXELS = 32_000_000
SIZE = 1024


def load_image(path: Path):
    if not path.is_file() or not 0 < path.stat().st_size <= MAX_IMAGE_BYTES:
        raise ValueError('Expected local image of at most 32 MiB')
    with warnings.catch_warnings():
        warnings.simplefilter('error', Image.DecompressionBombWarning)
        with Image.open(path) as im:
            if im.format not in ('PNG','JPEG','WEBP') or im.width*im.height > MAX_PIXELS or getattr(im,'n_frames',1)!=1:
                raise ValueError('Expected single PNG/JPEG/WebP, at most 32 million pixels')
            return ImageOps.exif_transpose(im).convert('RGBA')


def prepare(image, *, background='auto', margin=.10, remove=None):
    if background not in ('auto','remove','keep') or not 0 <= margin <= .40:
        raise ValueError('Invalid background mode or margin')
    image = image.convert('RGBA')
    alpha = image.getchannel('A')
    if background == 'remove' or (background == 'auto' and alpha.getextrema() == (255,255)):
        if remove is None:
            raise ValueError('Background removal backend required')
        image = remove(image).convert('RGBA')
    alpha = np.asarray(image.getchannel('A'))
    # Use row/column reductions rather than two large arrays of foreground indices.
    mask = alpha > 16
    rows = np.flatnonzero(mask.any(axis=1)); cols = np.flatnonzero(mask.any(axis=0))
    if not len(rows) or not len(cols):
        raise ValueError('Empty foreground')
    box = (int(cols[0]),int(rows[0]),int(cols[-1])+1,int(rows[-1])+1)
    crop = image.crop(box)
    extent = round(SIZE*(1-2*margin))
    scale = min(extent/crop.width,extent/crop.height)
    crop = crop.resize((max(1,round(crop.width*scale)),max(1,round(crop.height*scale))),Image.Resampling.LANCZOS)
    result = Image.new('RGB',(SIZE,SIZE),(0,0,0))
    result.paste(crop.convert('RGB'),((SIZE-crop.width)//2,(SIZE-crop.height)//2),crop.getchannel('A'))
    return result


class BackgroundRemover:
    def __init__(self, model='u2net'):
        if model not in ('u2net','isnet-general-use'):
            raise ValueError('Unsupported background model')
        self.model=model; self.session=None
    def __call__(self, image):
        from rembg import new_session, remove
        if self.session is None:
            self.session = new_session(self.model, providers=['CPUExecutionProvider'])
        return remove(image, session=self.session)
