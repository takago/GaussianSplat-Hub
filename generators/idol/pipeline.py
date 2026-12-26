"""Lazy CUDA runner. A process owns a single pipeline; no HTTP or server secrets."""
import gc
from time import perf_counter
from importlib.metadata import version
from packaging.version import Version
from .models import COMPONENTS, snapshots
from .export_spz import attributes, check_count


class IdolPipeline:
    def __init__(self, cache):
        self.cache=cache; self.pipe=None; self.torch=None

    def load(self):
        if self.pipe is not None: return 0.0
        import torch
        self.torch=torch
        if Version(version('diffusers')) < Version('0.43.0'):
            raise RuntimeError('Diffusers 0.43 or newer is required')
        if not torch.cuda.is_available() or not torch.cuda.is_bf16_supported():
            raise RuntimeError('CUDA GPU with BF16 support is required')
        from diffusers import ModularPipeline
        blocks, weights=snapshots(self.cache)
        start=perf_counter()
        # Explicit local snapshots, not mutable Hub main. The five weight
        # sources are overridden; scheduler is constructed from its config.
        try:
            self.pipe=ModularPipeline.from_pretrained(str(blocks),trust_remote_code=True,local_files_only=True)
            self.pipe.load_components(dtype=torch.bfloat16,
                pretrained_model_name_or_path={name:str(weights) for name in COMPONENTS},
                local_files_only=True)
            self.pipe.to('cuda')
            torch.cuda.synchronize()
            return perf_counter()-start
        except BaseException:
            self.close(); raise

    def generate(self, image, count, seed):
        check_count(count)
        if type(seed) is not int or not 0<=seed<2**63:
            raise ValueError('Seed must be 0..2^63-1')
        if self.pipe is None: raise RuntimeError('Call load first')
        torch=self.torch
        torch.cuda.synchronize(); start=perf_counter()
        with torch.inference_mode():
            result=self.pipe(image=image,num_gaussians=count,num_inference_steps=50,
                generator=torch.Generator('cuda').manual_seed(seed),output='gaussians')
        torch.cuda.synchronize(); inference=perf_counter()-start
        start=perf_counter()
        # Model-card list-output returns an envelope; single output normally
        # returns the Gaussian mapping directly. Accept both without guessing.
        if 'gaussians' in result: result=result['gaussians']
        a=attributes(result,expected_count=count)
        del result
        return a,inference,perf_counter()-start

    def close(self):
        self.pipe=None
        gc.collect()
        if self.torch is not None and self.torch.cuda.is_available():
            self.torch.cuda.empty_cache()
