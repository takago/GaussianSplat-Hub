"""Idol standalone generation and independent Generator API CLI."""
import argparse
import json
import os
from pathlib import Path
import shutil
import sys
import tempfile
from time import perf_counter
from importlib.metadata import version
from .models import BLOCKS_REV, WEIGHTS_REV, SPZ_REV, snapshots, check_spz_revision
from .prepare import load_image, prepare, BackgroundRemover
from .export_spz import check_count, encode, compare_reference


def generate(args):
    check_count(args.gaussians)
    if not 0<=args.seed<2**63 or not 1<=args.repeat<=10 or not 0<=args.margin<=.40:
        raise ValueError('Invalid seed, repeat or margin')
    output=args.output_dir.resolve()
    if output.exists(): raise FileExistsError(f'Output directory already exists: {output}')
    image=load_image(args.input)
    # Model downloads are explicit. rembg's first use may fetch its ONNX model.
    os.environ['HF_HUB_OFFLINE']='1'
    from .pipeline import IdolPipeline
    runner=IdolPipeline(args.cache)
    output.parent.mkdir(parents=True,exist_ok=True)
    staging=Path(tempfile.mkdtemp(prefix='.idol-',dir=output.parent))
    reports=[]; torch=None
    try:
        start=perf_counter(); prepared=prepare(image,background=args.background,margin=args.margin,
            remove=BackgroundRemover(args.bg_model)); prepare_s=perf_counter()-start
        prepared.save(staging/'prepared.png')
        # A thumbnail of the input, not a claim of rendered output.
        thumb=prepared.copy(); thumb.thumbnail((512,512)); thumb.save(staging/'thumbnail.png')
        print('[Idol] Loading pinned snapshots',flush=True)
        import torch
        if not torch.cuda.is_available(): raise RuntimeError('CUDA unavailable')
        check_spz_revision()
        torch.cuda.reset_peak_memory_stats()
        load_s=runner.load()
        load_peak=torch.cuda.max_memory_allocated(); load_reserved=torch.cuda.max_memory_reserved()
        for i in range(args.repeat):
            dest=staging if args.repeat==1 else staging/f'run-{i+1:03d}'
            dest.mkdir(exist_ok=True)
            torch.cuda.reset_peak_memory_stats()
            print(f'[Idol] Generating {args.gaussians:,} Gaussians ({i+1}/{args.repeat})',flush=True)
            a,infer_s,transfer_s=runner.generate(prepared,args.gaussians,args.seed)
            start=perf_counter(); meta=encode(a,dest/'model.spz'); encode_s=perf_counter()-start
            report={'run':i+1,'gaussian_count':meta['gaussian_count'],'retained_count':meta['retained_count'],
                    'bytes':(dest/'model.spz').stat().st_size,'inference_s':infer_s,'transfer_and_attributes_s':transfer_s,
                    'encode_and_validate_s':encode_s,'peak_cuda_allocated_bytes':torch.cuda.max_memory_allocated(),
                    'peak_cuda_reserved_bytes':torch.cuda.max_memory_reserved()}
            if args.compare_ply:
                report['reference_max_abs_errors']=compare_reference(a,dest/'model.spz',dest)
            del a
            reports.append(report); print(json.dumps(report),flush=True)
    finally:
        try: runner.close()
        except Exception:
            shutil.rmtree(staging,ignore_errors=True); raise
        if sys.exc_info()[0] is not None: shutil.rmtree(staging,ignore_errors=True)
    try:
        summary={'generator':'idol','blocks_revision':BLOCKS_REV,'weights_revision':WEIGHTS_REV,'spz_revision':SPZ_REV,
            'packages':{p:version(p) for p in ('torch','diffusers','transformers','accelerate','safetensors','spz','rembg','onnxruntime')},
            'device':torch.cuda.get_device_name(),'cuda':torch.version.cuda,'seed':args.seed,'num_inference_steps':50,'background':args.background,
            'background_model':args.bg_model,'margin':args.margin,'prepare_s':prepare_s,'load_s':load_s,
            'load_peak_cuda_allocated_bytes':load_peak,'load_peak_cuda_reserved_bytes':load_reserved,
            'after_unload_allocated_bytes':torch.cuda.memory_allocated(),'after_unload_reserved_bytes':torch.cuda.memory_reserved(),
            'thumbnail_kind':'prepared_input','runs':reports}
        (staging/'report.json').write_text(json.dumps(summary,indent=2)+'\n')
        if output.exists(): raise FileExistsError(output)
        staging.rename(output)
    except BaseException:
        shutil.rmtree(staging,ignore_errors=True); raise
    print(f'[Idol] Saved {output}',flush=True)


def main(argv=None):
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--cache',type=Path,default=Path(os.environ.get('GS_IDOL_CACHE','~/.cache/gaussiansplat-idol')).expanduser())
    sub=p.add_subparsers(dest='command',required=True)
    d=sub.add_parser('download',help='Download pinned snapshots; review their licenses and source')
    d.add_argument('--accept-model-licenses',action='store_true',required=True)
    s=sub.add_parser('generate',help='Generate into a new directory; no server mutation')
    s.add_argument('--input',type=Path,required=True);s.add_argument('--output-dir',type=Path,required=True)
    s.add_argument('--gaussians',type=int,default=262144);s.add_argument('--seed',type=int,default=42)
    s.add_argument('--background',choices=('auto','remove','keep'),default='auto')
    s.add_argument('--bg-model',choices=('u2net','isnet-general-use'),default='u2net')
    s.add_argument('--margin',type=float,default=.10);s.add_argument('--repeat',type=int,default=1)
    s.add_argument('--compare-ply',action='store_true')
    from generators.api import add_args, run_args
    add_args(sub.add_parser('serve',help='Run independent Generator API v1 server'))
    args=p.parse_args(argv)
    if args.command=='download':
        for path in snapshots(args.cache,download=True): print(path)
    elif args.command=='serve': run_args(args)
    else: generate(args)

if __name__=='__main__': main()
