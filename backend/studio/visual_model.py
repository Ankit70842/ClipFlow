"""Small local diffusion backgrounds, with a real hardware benchmark record."""
from pathlib import Path
import json,hashlib,re
from backend.studio.local_process import execute
from backend.generation.media import MediaError,digest

ROOT=Path(__file__).resolve().parents[2]
MODEL=ROOT/'models/dreamshaper/DreamShaper_8_pruned.safetensors'
NEGATIVE='people, person, character, human, animal, letters, words, text, watermark, logo, collage, split image, blurry, low detail, distorted perspective'
ENVIRONMENTS={
 'bakery':'interior of an old European patisserie at midnight, ornate walnut shelves, many colorful pastries, glowing brick oven, copper cookware, warm golden practical lights, turquoise window moonlight, richly detailed painted plaster, cinematic depth',
 'alley':'narrow winding European cobblestone alley at night after rain, warm glowing patisserie windows, old stone arches, ivy and flower pots, layered buildings, wet reflective cobblestones, blue moonlight and amber lanterns, atmospheric haze, eye level street perspective',
 'rooftop':'steep tiled rooftops of an old European village at night, moonlit clouds and distant warm windows, richly detailed roof tiles and chimneys, atmospheric depth',
 'garden':'walled moonlit secret garden, lush ferns and mossy stones, blooming flowers, fireflies, ancient stone arches, warm lanterns, atmospheric depth'}
STYLES={'cinematic':'cinematic animated feature environment concept art, painterly realism, intricate believable materials, dramatic chiaroscuro, volumetric lighting, exquisite details, art directed composition',
 'storybook':'gouache storybook illustration, richly textured brushwork, whimsical sophisticated animated film art, luminous color harmony, hand painted depth',
 'noir':'cinematic noir illustration, deep inky shadows, silver moonlight, a few warm amber lights, dramatic high contrast, detailed wet urban architecture'}

def image(prompt,path,seed,guard,steps=24,width=576,height=896):
    path=Path(path);path.parent.mkdir(parents=True,exist_ok=True)
    proof=ROOT/'models/dreamshaper/provenance.json'
    if not MODEL.is_file() or not proof.is_file() or not json.loads(proof.read_text()).get('commercial_images_permitted'):
        raise MediaError('Verified local visual model and commercial image permissions are required')
    exe=ROOT/'.tools/sd-vulkan/sd-cli.exe'
    command=[exe,'-m',MODEL,'-p',prompt,'-n',NEGATIVE,'-o',path,'-W',width,'-H',height,'--steps',steps,'--cfg-scale','6.5','--sampling-method','dpm++2m','--scheduler','karras','-s',seed,'-t','4','--vae-tiling','--backend','diffusion=vulkan0,vae=vulkan0,clip=cpu']
    elapsed=execute(command,path.parent,guard,'diffusion.log',timeout=900)
    if not path.is_file():raise MediaError('Visual model produced no image')
    log=(path.parent/'diffusion.log').read_text(errors='replace')
    result={'model':'DreamShaper 8 (SD1.5 family)','backend':'Vulkan diffusion/VAE; CPU text encoder','seed':seed,'steps':steps,'width':width,'height':height,'seconds':elapsed,
        'image_sha256':digest(path),'prompt':prompt,'device_log':[l for l in log.splitlines() if re.search('RTX|VRAM|buffer size|Vulkan device',l,re.I)][:16],
        'source':'https://huggingface.co/Lykon/DreamShaper','permission_source':'https://civitai.com/api/v1/models/4384','kind':'text-to-image, not a generative video benchmark','cost_paise':0}
    path.with_suffix('.json').write_text(json.dumps(result,indent=2),encoding='utf8');return result

def assets(plan,folder,guard):
    folder=Path(folder);result={}
    for i,environment in enumerate(sorted({s.environment for s in plan.shots})):
        prompt=ENVIRONMENTS[environment]+', '+STYLES[plan.style]+', no people, no characters, no writing'
        key=hashlib.sha256((prompt+str(plan.seed)).encode()).hexdigest()[:16]
        path=ROOT/'media/cinematic/visual-assets'/f'{key}.png'
        valid=False
        if path.exists() and path.with_suffix('.json').exists():
            try:valid=digest(path)==json.loads(path.with_suffix('.json').read_text())['image_sha256']
            except (ValueError,KeyError):pass
        if not valid:image(prompt,path,plan.seed+i,guard)
        import shutil
        shutil.copyfile(path,folder/f'environment-{environment}.png')
        result[environment]=json.loads(path.with_suffix('.json').read_text())
    (folder/'visual-assets.json').write_text(json.dumps(result,indent=2),encoding='utf8');return result
