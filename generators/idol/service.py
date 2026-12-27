"""Generator engine shared by the standalone HTTP service. No catalogue connection."""
import json, logging, os, shutil, time
from .prepare import load_image, prepare, BackgroundRemover
from .export_spz import encode
from server.formats import inspect_spz
LOG=logging.getLogger('gs-generator')

class Engine:
    def __init__(self,generator,cache,fixture=None,idle_seconds=300,mock_delay=0,unisharp=None):
        self.generator=generator;self.cache=cache;self.fixture=fixture;self.idle_seconds=idle_seconds;self.mock_delay=mock_delay
        self.runner=None;self.remover=None;self.unisharp=unisharp;self.last_used=time.monotonic()
        if generator in ('mock','mock-scene'):
            if fixture is None:raise ValueError('Mock worker requires --fixture (existing SPZ v4)')
            inspect_spz(fixture)
        elif generator not in ('idol','unisharp') or fixture is not None:raise ValueError('Unsupported generator or fixture')
        if generator=='unisharp' and unisharp is None:raise ValueError('UniSHARP adapter required')
    def unload(self):
        if self.runner is not None:
            self.runner.close();self.runner=None;LOG.info('Idol model unloaded')
    def close(self):self.unload();self.remover=None
    def idle(self):
        if self.runner is not None and time.monotonic()-self.last_used>=self.idle_seconds:self.unload()
    def generate(self,source,params,work,hb):
        self.idle()
        image=load_image(source);model=work/'model.spz';thumb=work/'thumbnail.png'
        try:
            if self.generator in ('mock','mock-scene'):
                # Test-only: copy a known valid file, never suggest the image was reconstructed.
                if self.generator=='mock-scene':
                    from generators.unisharp.runner import prepare_scene
                    prepared=prepare_scene(image,params['projection'])
                else:prepared=prepare(image,background='keep',margin=params['margin'])
                hb.stage('generating')
                end=time.monotonic()+self.mock_delay
                while time.monotonic()<end:
                    hb.check();time.sleep(min(.2,max(0,end-time.monotonic())))
                hb.stage('encoding');shutil.copyfile(self.fixture,model)
            elif self.generator=='unisharp':
                prepared=self.unisharp.generate(image,params['projection'],work,hb)
            else:
                if self.remover is None:self.remover=BackgroundRemover('u2net')
                prepared=prepare(image,background=params['background'],margin=params['margin'],remove=self.remover)
                hb.stage('loading')
                os.environ['HF_HUB_OFFLINE']='1'
                from .models import check_spz_revision
                from .pipeline import IdolPipeline
                check_spz_revision()
                if self.runner is None:self.runner=IdolPipeline(self.cache)
                load_s=self.runner.load();torch=self.runner.torch;torch.cuda.reset_peak_memory_stats()
                hb.stage('generating');a,infer_s,transfer_s=self.runner.generate(prepared,params['gaussians'],params['seed'])
                hb.stage('encoding');t=time.perf_counter();encode(a,model);del a
                LOG.info('Idol metrics %s',json.dumps(dict(load_s=load_s,inference_s=infer_s,transfer_s=transfer_s,encode_s=time.perf_counter()-t,peak_cuda_allocated_bytes=torch.cuda.max_memory_allocated(),peak_cuda_reserved_bytes=torch.cuda.max_memory_reserved())))
            prepared.thumbnail((512,512));prepared.save(thumb)
            hb.check()
        except BaseException:
            self.unload();raise
        finally:
            self.last_used=time.monotonic()
            if self.idle_seconds==0:self.unload()
