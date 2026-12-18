"""Same-process WanGP headless invocation with exact CUDA allocator high-water metrics."""
import json,os,runpy,sys,time
from pathlib import Path
target=Path(sys.argv[1]);sys.argv=[str(target),*sys.argv[2:]];sys.path.insert(0,str(target.parent))
start=time.monotonic()
try:runpy.run_path(str(target),run_name='__main__')
finally:
    import torch
    report={'seconds':round(time.monotonic()-start,3),'peak_cuda_allocated_bytes':torch.cuda.max_memory_allocated() if torch.cuda.is_initialized() else None,'peak_cuda_reserved_bytes':torch.cuda.max_memory_reserved() if torch.cuda.is_initialized() else None,'scope':'PyTorch allocator in generation process; excludes driver and other processes'}
    Path(os.environ['WANGP_SAMPLE_METRICS']).write_text(json.dumps(report,indent=2),encoding='utf8')
