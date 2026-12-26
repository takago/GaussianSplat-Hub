"""Fixed upstream snapshots. Download is explicit and does not execute model code."""
from pathlib import Path

BLOCKS_REPO = 'OzzyGT/idol_custom_blocks'
BLOCKS_REV = '9bf98bdee814787ad25b805fdfdfc9e145d95e1b'
WEIGHTS_REPO = 'OzzyGT/idol_diffusers'
WEIGHTS_REV = '356fa10b889cb238c6536c6f0fc92548c3171081'
COMPONENTS = ('transformer', 'octree_decoder', 'gaussian_decoder', 'image_encoder', 'vae')
SPZ_REV = '467602e5fb483717f1b83a7cc3b63a11d1f1b6ab'


def snapshots(cache: Path, *, download: bool = False):
    from huggingface_hub import snapshot_download
    cache = cache.resolve()
    cache.mkdir(parents=True, exist_ok=True)
    blocks = Path(snapshot_download(BLOCKS_REPO, revision=BLOCKS_REV, cache_dir=cache,
        local_files_only=not download, allow_patterns=['*.py','*.json','README.md','LICENSE','NOTICE']))
    weights = Path(snapshot_download(WEIGHTS_REPO, revision=WEIGHTS_REV, cache_dir=cache,
        local_files_only=not download, allow_patterns=['*.json','*.safetensors','README.md','LICENSE*','NOTICE']))
    if not (blocks/'modular_config.json').is_file() or not (blocks/'modular_model_index.json').is_file():
        raise RuntimeError('Incomplete Idol code snapshot; run download')
    for name in COMPONENTS:
        if not (weights/name/'config.json').is_file() or not list((weights/name).glob('*.safetensors')):
            raise RuntimeError(f'Incomplete Idol weights: {name}; run download')
    return blocks, weights


def check_spz_revision():
    import json
    from importlib.metadata import distribution, PackageNotFoundError
    try:
        provenance = json.loads(distribution('spz').read_text('direct_url.json') or '{}')
    except (PackageNotFoundError, ValueError) as e:
        raise RuntimeError('Install the pinned SPZ encoder via requirements-convert.txt') from e
    if provenance.get('vcs_info', {}).get('commit_id') != SPZ_REV:
        raise RuntimeError('Install the pinned SPZ encoder via requirements-convert.txt (VCS revision mismatch)')
