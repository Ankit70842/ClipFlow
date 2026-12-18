"""One offline backend/config check and tiny CUDA fallback test; no model loading."""
import json,sys
from pathlib import Path
src,config,report=map(Path,sys.argv[1:4]);sys.path.insert(0,str(src))
import torch
from shared.kernels import fp8_backend,int8_backend
settings=json.loads(config.read_text())
fp8_values=[v for _,v in fp8_backend.CHOICES];int8_values=[v for _,v in int8_backend.CHOICES]
assert settings['fp8_kernels'] in fp8_values,'Invalid installed-version FP8 backend'
assert settings['int8_kernels'] in int8_values,'Invalid installed-version INT8 backend'
assert settings['transformer_quantization']==settings['text_encoder_quantization']=='int8'
assert settings['profile']==5
fp8_route=fp8_backend.resolve_backend(settings['fp8_kernels'])
int8_route=int8_backend.resolve_backend(settings['int8_kernels'],'precise')
assert int8_route[0]=='pytorch' and fp8_route[0]==('pytorch','pytorch')
assert torch.cuda.is_available(),'Existing CUDA environment is unavailable'
name=torch.cuda.get_device_name(0);capability=torch.cuda.get_device_capability(0)
assert '4050' in name,'Unexpected GPU destination'
with torch.inference_mode():
    weight=torch.ones((16,16),dtype=torch.int8,device='cuda')
    inputs=torch.ones((1,16),dtype=torch.float16,device='cuda')
    output=torch.nn.functional.linear(inputs,weight.to(torch.float16)*.125)
    assert torch.isfinite(output).all() and torch.allclose(output,torch.full_like(output,2))
    torch.cuda.synchronize()
report.write_text(json.dumps({'passed':True,'supported_fp8':fp8_values,'supported_int8':int8_values,'fp8_route':fp8_route,'int8_route':int8_route,'gpu':name,'compute_capability':capability,'compatibility':'Tiny INT8-weight dequantization and FP16 linear test on the selected PyTorch fallback; no optimized INT8 kernel or full-model fit claim','weights_loaded':False},indent=2),encoding='utf8')
