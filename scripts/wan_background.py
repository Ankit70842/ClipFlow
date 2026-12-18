"""Single approved WanGP install -> reference -> scene job. No Codex supervision.

Uses a metered HTTPS tunnel for ALL setup traffic, resumable artifact downloads,
an isolated runtime, offline inference and native Windows resource counters.
"""
from pathlib import Path
import sys
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
import ctypes,hashlib,json,math,os,select,shutil,socket,socketserver,sqlite3,subprocess,tarfile,threading,time,traceback,urllib.request,zipfile
from backend.process_lock import ProcessLock
from backend.database import Database
from backend.business.service import Business
from backend.notifications import Notifications
from backend.studio.policy import Governor
from backend.workers.queue import Queue

REV='72d507536e49e624208efd04c565632ac581dea3'
AREA=ROOT/'.tools/wangp';STATE=ROOT/'data/ai-video/approved-job.json'
CAP=25_000_000_000;FLAGS=getattr(subprocess,'CREATE_NO_WINDOW',0)|getattr(subprocess,'BELOW_NORMAL_PRIORITY_CLASS',0)
MIN_FREE_RAM_GIB=5.5  # Profile 5 streams model parts; 10 GiB free was an unnecessarily high admission gate on a 16 GiB PC.
PROMPT=('An original red panda mountain scout wearing a weathered teal scarf, expressive amber eyes, standing on a moss-covered stone balcony above an immense mist-filled Himalayan valley, '
        'distant monumental cliffside monastery with warm lanterns and intricate carved timber, a tiny elegant airship in the distance, cascading waterfalls, lush ferns, wet stone reflections, '
        'wind catching the scarf, blue hour with golden shafts of sunlight through storm clouds, cinematic animated feature film still, believable richly textured fur, beautifully detailed environment, '
        'natural anatomy, single character waist-up in foreground, three quarter view, deep layered composition, dramatic atmospheric perspective, exquisite cinematic lighting, no text')
MOTION=('The red panda scout notices the distant airship: ears perk up, eyes widen with delighted surprise, then the head gently turns toward the valley and one paw rises to the chest. '
        'The scarf and fine fur move naturally in a soft mountain breeze. Mist drifts between the cliffs and waterfalls flow. '
        'Camera makes a slow smooth dolly forward with subtle rightward parallax. One continuous cinematic shot, stable character identity and anatomy, restrained believable motion, no cuts, no transformation.')

def atomic(path,data):
    path=Path(path);path.parent.mkdir(parents=True,exist_ok=True);tmp=path.with_suffix(path.suffix+'.tmp');tmp.write_text(json.dumps(data,indent=2),encoding='utf8');tmp.replace(path)
def sha(path):
    with Path(path).open('rb') as f:return hashlib.file_digest(f,'sha256').hexdigest()
def memory():
    class M(ctypes.Structure):
        _fields_=[('length',ctypes.c_ulong),('load',ctypes.c_ulong)]+[(n,ctypes.c_ulonglong) for n in ('total','available','commit_limit','commit_free','virtual','virtual_free','extended')]
    m=M();m.length=ctypes.sizeof(m)
    if not ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(m)):raise RuntimeError('Cannot verify physical memory')
    return {'total_ram':m.total,'available_ram':m.available,'system_commit':m.commit_limit-m.commit_free}
def gpu():
    r=subprocess.run(['nvidia-smi','--query-gpu=memory.total,memory.used,memory.free,temperature.gpu','--format=csv,noheader,nounits'],capture_output=True,text=True,timeout=8,creationflags=FLAGS,check=True)
    total,used,free,temp=map(float,r.stdout.splitlines()[0].split(','));return {'gpu_total_mib':total,'gpu_used_mib':used,'gpu_free_mib':free,'temperature_c':temp}

class Meter:
    """Count encrypted bytes before forwarding; rounded-up reservations survive crashes."""
    def __init__(self):
        self.path=AREA/'network-budget.json';self.lock=threading.Lock()
        self.used=json.loads(self.path.read_text())['reserved_bytes'] if self.path.exists() else 3_000_000
        self.reserved=self.used
    def add(self,n):
        with self.lock:
            target=self.used+n
            reserved=math.ceil(target/1048576)*1048576
            if reserved>CAP:raise RuntimeError('Approved 25 GB transfer cap reached')
            if reserved>self.reserved:atomic(self.path,{'reserved_bytes':reserved,'cap_bytes':CAP});self.reserved=reserved
            self.used=target

class Tunnel(socketserver.StreamRequestHandler):
    def handle(self):
        try:
            method,authority,_=self.rfile.readline(8192).decode().strip().split(' ',2)
            while self.rfile.readline(8192) not in (b'\r\n',b'\n',b''):pass
            host,port=authority.rsplit(':',1)
            allowed=('github.com','githubusercontent.com','pythonhosted.org','pypi.org','pytorch.org','huggingface.co','hf.co','python.org')
            if method!='CONNECT' or port!='443' or not any(host==d or host.endswith('.'+d) for d in allowed):raise RuntimeError('Unapproved download destination')
            with socket.create_connection((host,443),timeout=30) as remote:
                self.connection.sendall(b'HTTP/1.1 200 Connection established\r\n\r\n');sockets=[self.connection,remote]
                while True:
                    ready,_,_=select.select(sockets,[],[],60)
                    if not ready:return
                    for source in ready:
                        data=source.recv(65536)
                        if not data:return
                        self.server.meter.add(len(data))
                        (remote if source is self.connection else self.connection).sendall(data)
        except Exception:return
class Proxy(socketserver.ThreadingTCPServer):allow_reuse_address=True;daemon_threads=True

class Job:
    def __init__(self):
        self.data=json.loads(STATE.read_text());self.folder=Path(self.data['output']);self.folder.mkdir(parents=True,exist_ok=True)
        self.db=Database(ROOT/'data/clipflow.db');self.db.migrate();self.governor=Governor(self.db)
        self.notices=Notifications(Business(self.db,Queue(self.db)),8765);self.last_gpu=0;self.last_sample={};self.hot=0;self.pressure=0
    def save(self,stage,**extra):
        self.data.update(stage=stage,updated_at=time.time(),**extra);atomic(STATE,self.data);atomic(self.folder/'status.json',self.data)
        with self.db.connect() as c:c.execute('INSERT INTO studio_runs VALUES(?,0,?) ON CONFLICT(key) DO UPDATE SET state_json=excluded.state_json',('wan-job:'+self.data['job_id'],json.dumps(self.data)))
    def notify(self,title,message):
        try:self.notices.local(title,message)
        except Exception:pass
    def guard(self,heavy=False):
        p=self.governor.policy()
        if p.public_enabled or not p.dry_run:raise RuntimeError('This approved sample requires public publishing to remain locked')
        with self.db.connect() as c:state=c.execute('SELECT state FROM automation_settings WHERE id=1').fetchone()[0]
        if state in ('paused','emergency_stopped'):raise RuntimeError('ClipFlow is paused or emergency-stopped; approved job stopped safely')
        if shutil.disk_usage(ROOT).free<50*2**30:raise RuntimeError('50 GiB free storage reserve unavailable')
        if heavy and self.governor.gaming():raise RuntimeError('Gaming detected; GPU job stopped safely')
    def wait_resources(self):
        deadline=time.monotonic()+6*3600;announced=False
        while time.monotonic()<deadline:
            self.guard();m=memory();g=gpu()
            with self.db.connect() as c:busy=c.execute("SELECT 1 FROM processing_jobs WHERE status='running' LIMIT 1").fetchone()
            if not busy and not self.governor.gaming() and m['available_ram']>=MIN_FREE_RAM_GIB*2**30 and g['gpu_free_mib']>=4400 and g['temperature_c']<75:
                self.data['start_resources']=m|g;return
            if not announced:
                self.save('waiting_for_safe_resources',state='waiting');self.notify('ClipFlow sample waiting','Cached installation ready. Profile 5 needs 5.5 GiB free RAM and 4.3 GiB free VRAM at admission, with runtime memory/thermal stops. Close games and memory-heavy apps; local wait is bounded to six hours.');announced=True
            time.sleep(60)
        raise RuntimeError('Safe memory/temperature conditions did not become available within six hours; installed cache retained')
    def telemetry(self,pid):
        m=memory()
        # Native process counters: observed peak working set includes child processes when psutil is available in the separate environment report.
        class C(ctypes.Structure):
            _fields_=[('cb',ctypes.c_ulong),('faults',ctypes.c_ulong)]+[(n,ctypes.c_size_t) for n in ('peak','rss','peak_pool','pool','peak_nonpaged','nonpaged','commit','peak_commit')]
        k=ctypes.windll.kernel32;k.OpenProcess.restype=ctypes.c_void_p;k.OpenProcess.argtypes=[ctypes.c_ulong,ctypes.c_int,ctypes.c_ulong];k.CloseHandle.argtypes=[ctypes.c_void_p]
        handle=k.OpenProcess(0x1000|0x10,False,pid);counters=C();counters.cb=ctypes.sizeof(counters)
        if handle:
            try:
                query=ctypes.windll.psapi.GetProcessMemoryInfo;query.argtypes=[ctypes.c_void_p,ctypes.POINTER(C),ctypes.c_ulong]
                if query(handle,ctypes.byref(counters),counters.cb):m.update(process_rss=counters.rss,process_peak_rss=counters.peak,process_commit=counters.commit)
            finally:k.CloseHandle(handle)
        if time.monotonic()-self.last_gpu>=5:self.last_sample=gpu();self.last_gpu=time.monotonic()
        return m|self.last_sample
    def command(self,args,name,cwd,env=None,heavy=False,timeout=7200):
        self.guard(heavy);started=time.monotonic();peak={};low=0
        with (self.folder/(name+'.log')).open('a',encoding='utf8') as log:
            proc=subprocess.Popen(list(map(str,args)),cwd=cwd,env=env,stdout=log,stderr=log,creationflags=FLAGS)
            try:
                while proc.poll() is None:
                    self.guard(heavy)
                    if time.monotonic()-started>timeout:raise TimeoutError(name+' exceeded its bounded time budget')
                    if not heavy:
                        low=low+1 if memory()['available_ram']<2**30 else 0
                        if low>=3:raise RuntimeError('Insufficient physical memory during installation; partial setup retained')
                    if heavy:
                        sample=self.telemetry(proc.pid)
                        for k,v in sample.items():peak[k]=min(peak.get(k,v),v) if k in ('available_ram','gpu_free_mib') else max(peak.get(k,0),v)
                        # Reserve physical RAM and halt sustained pressure rather than changing the page file.
                        low=low+1 if sample['available_ram']<2*2**30 or sample.get('process_commit',0)>9*2**30 or sample.get('gpu_free_mib',1000)<180 else 0
                        self.hot=self.hot+1 if sample.get('temperature_c',0)>=84 else 0
                        if low>=5 or self.hot>=8:raise RuntimeError('Sustained memory pressure or GPU temperature limit; sample safely stopped')
                    time.sleep(2)
            finally:
                if proc.poll() is None:
                    subprocess.run(['taskkill.exe','/PID',str(proc.pid),'/T','/F'],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,creationflags=FLAGS,timeout=15)
                    proc.wait(timeout=10)
                self.data.setdefault('measurements',{})[name]={'seconds':round(time.monotonic()-started,3),'peak_observed':peak,'peak_scope':'Process working-set high-water plus sampled whole-GPU VRAM; exact CUDA allocated/reserved peaks recorded separately by sample wrapper'}
                self.save(self.data['stage'])
        if proc.returncode:raise RuntimeError(name+' failed; see '+name+'.log (no automatic speculative fixes)')
    def request(self,url):
        return self.opener.open(urllib.request.Request(url,headers={'User-Agent':'ClipFlow-approved-WanGP-job'}),timeout=60)
    def metadata(self,url):
        with self.request(url) as r:return json.load(r)
    def download(self,url,path,expected_sha=None):
        path=Path(path);path.parent.mkdir(parents=True,exist_ok=True);proof=path.with_suffix(path.suffix+'.complete.json')
        if path.is_file() and proof.is_file() and json.loads(proof.read_text())['size']==path.stat().st_size:return
        part=path.with_suffix(path.suffix+'.partial')
        for attempt in range(2):
            offset=part.stat().st_size if part.exists() else 0
            try:
                self.guard();request=urllib.request.Request(url,headers={'User-Agent':'ClipFlow-approved-WanGP-job',**({'Range':'bytes='+str(offset)+'-'} if offset else {})})
                with self.opener.open(request,timeout=60) as r:
                    if offset and r.status!=206:raise RuntimeError('Server refused resumable download; partial file retained')
                    expected=int(r.headers.get('Content-Length','0'))+offset
                    with part.open('ab') as f:
                        while chunk:=r.read(1024*1024):f.write(chunk);self.guard()
                if expected and part.stat().st_size!=expected:raise OSError('Incomplete download')
                digest=sha(part)
                if expected_sha and digest!=expected_sha:raise RuntimeError('Publisher SHA256 mismatch; artifact rejected')
                part.replace(path);atomic(proof,{'size':path.stat().st_size,'sha256':digest,'url':url});return
            except (OSError,TimeoutError):
                if attempt:raise
                time.sleep(5)
    def install(self):
        self.save('installing',state='running');src=AREA/'src'/('WanGP-'+REV);python=AREA/'python/python.exe';venv=AREA/'env/Scripts/python.exe'
        if not (src/'clipflow-source-ready.json').is_file():
            archive=AREA/'downloads'/('WanGP-'+REV+'.zip');self.download('https://codeload.github.com/DeepBeepMeep/WanGP/zip/'+REV,archive)
            with zipfile.ZipFile(archive) as z:
                base=(AREA/'src').resolve()
                for member in z.infolist():
                    if not (base/member.filename).resolve().is_relative_to(base) or (member.external_attr>>16)&0o170000==0o120000:raise RuntimeError('Unsafe archive member')
                z.extractall(base)
            atomic(src/'clipflow-source-ready.json',{'revision':REV})
        if not python.is_file():
            release=self.metadata('https://api.github.com/repos/astral-sh/python-build-standalone/releases/latest')
            asset=next(a for a in release['assets'] if a['name'].startswith('cpython-3.11.') and a['name'].endswith('x86_64-pc-windows-msvc-install_only_stripped.tar.gz'))
            archive=AREA/'downloads'/asset['name'];digest=asset.get('digest','');self.download(asset['browser_download_url'],archive,digest[7:] if digest.startswith('sha256:') else None)
            with tarfile.open(archive) as t:t.extractall(AREA,filter='data')
        if not venv.is_file():self.command([python,'-m','venv',AREA/'env'],'create-environment',ROOT,self.env,timeout=180)
        ready=AREA/'environment-ready.json'
        if not ready.exists():
            self.command([venv,'-m','pip','install','--disable-pip-version-check','--no-input','--retries','1','--timeout','45','--index-url','https://pypi.org/simple','--extra-index-url','https://download.pytorch.org/whl/cu130','torch==2.10.0+cu130','torchvision==0.25.0+cu130','torchaudio==2.10.0+cu130','-r',src/'requirements.txt'],'install',src,self.env,timeout=7200)
            self.command([venv,'-c','import torch; assert torch.cuda.is_available(); print(torch.__version__,torch.cuda.get_device_name(0))'],'cuda-validation',src,self.env,timeout=120)
            atomic(ready,{'revision':REV,'python':str(venv),'torch':'2.10.0 CUDA13','completed_at':time.time()})
        self.save('downloading_selected_models')
        for repo,names in [('DeepBeepMeep/Wan2.2',['wan2.2_text2video_5B_quanto_mbf16_int8.safetensors','Wan2.2_VAE.safetensors']),('DeepBeepMeep/Wan2.1',['umt5-xxl/models_t5_umt5-xxl-enc-quanto_int8.safetensors','umt5-xxl/special_tokens_map.json','umt5-xxl/spiece.model','umt5-xxl/tokenizer.json','umt5-xxl/tokenizer_config.json'])]:
            info=self.metadata('https://huggingface.co/api/models/'+repo);revision=info['sha']
            for name in names:
                parent=name.rsplit('/',1)[0] if '/' in name else ''
                listing=self.metadata('https://huggingface.co/api/models/'+repo+'/tree/'+revision+('/'+parent if parent else '')+'?limit=1000')
                entry=next(x for x in listing if x['path']==name)
                self.download('https://huggingface.co/'+repo+'/resolve/'+revision+'/'+name,src/'ckpts'/name,entry.get('lfs',{}).get('oid'))
        self.save('installation_completed',installation_completed=True,download_reserved_bytes=self.meter.reserved)
        self.notify('ClipFlow WanGP installed','Job '+self.data['installation_job_id']+'. Isolated CUDA environment and selected cached models ready. The one approved sample starts only when resources are safe.')
        return src,venv
    def check_dependencies(self,src,venv):
        self.save('dependency_import_check',state='running')
        checker=ROOT/'scripts/wan_dependency_check.py';reports={}
        # Keep preflight offline. Only the explicit missing-Pillow repair uses the metered proxy.
        offline=self.env|{'HF_HUB_OFFLINE':'1','TRANSFORMERS_OFFLINE':'1','HTTP_PROXY':'http://127.0.0.1:9','HTTPS_PROXY':'http://127.0.0.1:9','ALL_PROXY':'http://127.0.0.1:9'}
        import importlib.metadata
        cached_version=next((d.version for d in importlib.metadata.distributions(path=[str(AREA/'env/Lib/site-packages')]) if d.metadata.get('Name','').lower()=='pillow'),None)
        for role,python in [('coordinator',Path(sys.executable)),('wangp',venv)]:
            report=self.folder/('dependencies-'+role+'.json')
            self.command([python,checker,role,report,src],'imports-'+role,src,offline,timeout=180)
            result=json.loads(report.read_text());reports[role]=result
            missing_pillow=any(e['module']=='PIL.Image' and e['type']=='ModuleNotFoundError' and "'PIL'" in e['error'] for e in result['errors'])
            if missing_pillow:
                if not self.data.get('pillow_repair_approved'):raise RuntimeError('Missing Pillow in '+str(python)+'; explicit dependency repair approval required')
                wanted=cached_version
                package='Pillow=='+wanted if wanted else 'Pillow'
                self.command([python,'-m','pip','install','--no-deps','--only-binary=:all:','--disable-pip-version-check','--no-input','--retries','1','--timeout','30','--index-url','https://pypi.org/simple',package],'repair-pillow-'+role,src,self.env,timeout=300)
                self.command([python,checker,role,report,src],'verify-imports-'+role,src,offline,timeout=180)
                result=json.loads(report.read_text());reports[role]=result
            if result['errors']:raise RuntimeError('Dependency import check failed in '+role+': '+json.dumps(result['errors'])[:900]+'; see '+str(report))
        self.save('dependency_import_check_passed',dependency_check_completed=True,pillow_repair_approved=False,dependency_environments={k:v['python'] for k,v in reports.items()})
    def sample(self,src,venv):
        if (self.folder/'validation.json').is_file():
            previous=json.loads((self.folder/'validation.json').read_text());video=Path(previous['video'])
            if not video.is_file() or sha(video)!=previous['sha256']:raise RuntimeError('Completed sample changed; refusing automatic regeneration')
            self.save('completed',state='completed',video=str(video));return
        self.wait_resources();self.save('reference_image',state='running')
        from backend.studio.visual_model import MODEL
        proof=ROOT/'models/dreamshaper/provenance.json'
        if not MODEL.is_file() or not json.loads(proof.read_text()).get('commercial_images_permitted'):raise RuntimeError('Existing authorized DreamShaper model is missing')
        reference=self.folder/'reference.png'
        reference_proof=self.folder/'reference-proof.json'
        if reference.is_file() and reference_proof.is_file() and sha(reference)!=json.loads(reference_proof.read_text())['sha256']:raise RuntimeError('Cached reference changed; refusing to regenerate')
        if not reference.is_file():
            self.command([ROOT/'.tools/sd-vulkan/sd-cli.exe','-m',MODEL,'-p',PROMPT,'-n','text, watermark, logo, collage, low detail, distorted face, deformed paws, extra limbs, duplicate character, blurry','-o',reference,'-W','480','-H','832','--steps','28','--cfg-scale','6.5','--sampling-method','dpm++2m','--scheduler','karras','-s','261126','-t','4','--vae-tiling','--backend','diffusion=vulkan0,vae=vulkan0,clip=cpu'],'reference',ROOT,self.env,True,timeout=1200)
        from PIL import Image
        with Image.open(reference) as im:im.verify()
        atomic(reference_proof,{'sha256':sha(reference),'model_sha256':json.loads(proof.read_text())['sha256'],'prompt':PROMPT,'seed':261126})
        self.wait_resources();self.save('motion_sample',state='running',reference_sha256=sha(reference))
        configdir=self.folder/'config';configdir.mkdir(exist_ok=True)
        config={'attention_mode':'auto','transformer_quantization':'int8','text_encoder_quantization':'int8','compile':'','int8_kernels':'disabled','fp8_kernels':'pytorch','profile':5,'vae_config':0,'keep_models_loaded':False,'transformer_types':['ti2v_2_2'],'notification_sound_enabled':0,'prompt_enhancer':'','video_hardware_encoding':'auto','background_video_save':False}
        atomic(configdir/'wgp_config.json',config)
        settings=json.loads((src/'models/_settings.json').read_text(encoding='utf8'))
        settings.update(json.loads((src/'defaults/ti2v_2_2.json').read_text(encoding='utf8')))
        settings.pop('model',None);settings.update(model_type='ti2v_2_2',base_model_type='ti2v_2_2',prompt=MOTION,negative_prompt='still image, frozen, jitter, flicker, face distortion, extra limbs, morphing, cuts, fast camera, text, watermark',image_start=str(reference),image_prompt_type='S',video_prompt_type='',resolution='480x832',video_length=81,sliding_window_size=81,sliding_window_overlap=1,num_inference_steps=50,force_fps='24',batch_size=1,repeat_generation=1,seed=261126,prompt_enhancer='',temporal_upsampling='',spatial_upsampling='')
        atomic(self.folder/'settings.json',settings)
        existing=list((self.folder/'outputs').rglob('*.mp4')) if (self.folder/'outputs').exists() else []
        offline=self.env|{'HF_HUB_OFFLINE':'1','TRANSFORMERS_OFFLINE':'1','_WANGP_LAUNCH_CHILD':'initial','HTTP_PROXY':'http://127.0.0.1:9','HTTPS_PROXY':'http://127.0.0.1:9','NO_PROXY':'','WANGP_SAMPLE_METRICS':str(self.folder/'cuda-peaks.json')}
        if not existing and not (self.folder/'backend-validation.json').is_file():
            self.command([venv,ROOT/'scripts/wan_config_check.py',src,configdir/'wgp_config.json',self.folder/'backend-validation.json'],'backend-validation',src,offline,timeout=120)
        # One real scene; no retry after a generation failure and no alternative models.
        args=[venv,ROOT/'scripts/wan_sample_entry.py',src/'wgp.py','--process',self.folder/'settings.json','--config',configdir,'--profile','5','--perc-reserved-mem-max','0.1','--max-ram','8','--max-vram','6','--offline','--output-dir',self.folder/'outputs']
        if not existing:
            self.save('configuration_preflight',state='running')
            self.command(args+['--dry-run'],'settings-preflight',src,offline,timeout=180)
            validation=(self.folder/'settings-preflight.log').read_text(errors='replace').rsplit('WanGP CLI Mode',1)[-1]
            if '[OK]' not in validation or '[INVALID]' in validation or '[ERROR]' in validation or 'Loaded 1 task(s)' not in validation:
                raise RuntimeError('Installed WanGP rejected full settings preflight; generation blocked. '+validation[-900:])
            atomic(self.folder/'settings-validation.json',{'passed':True,'validator':'Installed WanGP CLI --dry-run / validate_task','revision':REV,'settings_sha256':sha(self.folder/'settings.json'),'config_sha256':sha(configdir/'wgp_config.json'),'scope':'Native startup, backend settings, model-specific bounds, prompt and reference validation; no model inference or proof of sufficient hardware'})
            if self.data.get('generation_attempted'):raise RuntimeError('The single generation attempt was interrupted; cached assets retained, no automatic full regeneration')
            self.save('motion_sample',generation_attempted=True)
            self.command(args,'generation',src,offline,True,timeout=7200)
        candidates=list((self.folder/'outputs').rglob('*.mp4'))
        if len(candidates)!=1:raise RuntimeError('Expected exactly one generated motion clip')
        from backend.generation.media import probe,ffmpeg
        video=candidates[0];info=probe(video)
        if not 3<=info['duration']<=5 or (info['width'],info['height'])!=(480,832):raise RuntimeError('Motion sample dimensions or duration failed validation')
        self.command([ffmpeg(),'-v','error','-i',video,'-f','null','-'],'decode-validation',ROOT,self.env,timeout=90)
        import av,numpy as np
        deltas=[];last=None
        with av.open(str(video)) as container:
            for i,frame in enumerate(container.decode(video=0)):
                if i%8:continue
                pixels=frame.reformat(width=64,height=96,format='rgb24').to_ndarray().astype(np.float32)
                if last is not None:deltas.append(float(np.abs(pixels-last).mean()))
                last=pixels
        motion=float(np.mean(deltas)) if deltas else 0
        if motion<.35:raise RuntimeError('Frozen or near-static scene rejected; output retained without automatic regeneration')
        atomic(self.folder/'validation.json',{'video':str(video),'sha256':sha(video),'media':info,'reference_sha256':sha(reference),'technical_passed':True,'coarse_motion_mean_pixel_delta':motion,'visual_review_required':True,'artistic_quality':'Coarse motion is not meaningful action or aesthetic proof; review expression, intended movement, consistency and composition','spending_paise':0,'public_enabled':False,'measurements':self.data.get('measurements',{}),'download_reserved_bytes':self.meter.reserved})
        self.save('completed',state='completed',video=str(video),spending_paise=0)
        self.notify('ClipFlow motion sample ready','Job '+self.data['job_id']+'. '+str(video)+'. Review visual quality before any production or publishing.')
    def run(self):
        AREA.mkdir(parents=True,exist_ok=True);lock=ProcessLock(AREA/'worker.lock');self.proxy=None
        try:
            if self.data.get('state')=='completed':return
            self.meter=Meter();self.proxy=Proxy(('127.0.0.1',0),Tunnel);self.proxy.meter=self.meter
            threading.Thread(target=self.proxy.serve_forever,daemon=True).start();url='http://127.0.0.1:'+str(self.proxy.server_address[1])
            self.opener=urllib.request.build_opener(urllib.request.ProxyHandler({'http':url,'https':url}))
            self.env=os.environ.copy()
            for name in ('http_proxy','https_proxy','all_proxy','no_proxy','HF_TOKEN','HUGGING_FACE_HUB_TOKEN','OPENAI_API_KEY','ANTHROPIC_API_KEY','DASHSCOPE_API_KEY'):self.env.pop(name,None)
            self.env.update(HTTP_PROXY=url,HTTPS_PROXY=url,ALL_PROXY=url,NO_PROXY='',PIP_DISABLE_PIP_VERSION_CHECK='1',PIP_NO_INPUT='1',PIP_CONFIG_FILE=os.devnull,PIP_CACHE_DIR=str(AREA/'pip-cache'),HF_HOME=str(AREA/'hf-cache'),HF_HUB_DISABLE_TELEMETRY='1',DO_NOT_TRACK='1',OMP_NUM_THREADS='4',OPENBLAS_NUM_THREADS='4',PYTHONUTF8='1')
            self.save('worker_started',state='running',pid=os.getpid())
            if self.data.get('installation_completed'):
                # Resume is strictly local: never run pip, resolve remote metadata or download again.
                src=AREA/'src'/('WanGP-'+REV);venv=AREA/'env/Scripts/python.exe'
                required=[venv,AREA/'environment-ready.json',src/'wgp.py',src/'ckpts/wan2.2_text2video_5B_quanto_mbf16_int8.safetensors',src/'ckpts/Wan2.2_VAE.safetensors',src/'ckpts/umt5-xxl/models_t5_umt5-xxl-enc-quanto_int8.safetensors']
                if any(not p.is_file() for p in required):raise RuntimeError('Completed installation cache is incomplete; refusing reinstall or download during resume')
                self.save('cached_installation_verified',state='running',resource_policy={'profile':5,'minimum_available_ram_gib':MIN_FREE_RAM_GIB,'maximum_planned_ram_gib':8,'runtime_physical_reserve_gib':2,'runtime_process_commit_limit_gib':9,'minimum_vram_mib':4400,'start_below_c':75,'thermal_stop_c':84})
            else:src,venv=self.install()
            if not self.data.get('dependency_check_completed'):self.check_dependencies(src,venv)
            self.sample(src,venv)
        except Exception as error:
            self.save('failed',state='failed',error=type(error).__name__+': '+str(error),spending_paise=0)
            with self.db.connect() as c:Business(self.db,Queue(self.db)).action(c,'blocked','WanGP approved job failed: '+str(error)[:450]+'. Logs: '+str(self.folder),'wan-job:'+self.data['job_id'])
            self.notify('ClipFlow WanGP job failed','Job '+self.data['job_id']+'. '+str(error)[:160]+'. Models and partial downloads retained.');traceback.print_exc()
        finally:
            if self.proxy:self.proxy.shutdown();self.proxy.server_close()
            lock.close()

if __name__=='__main__':Job().run()
