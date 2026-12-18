"""Audio-only delivery derivatives. Original files and video packets are immutable."""
import hashlib,json,time
from pathlib import Path
import av
from backend.generation.media import ffmpeg,Interrupted
from backend.studio.local_process import execute
from backend.pipeline.rights import RightsGate

ROOT=Path(__file__).resolve().parents[2]
PROFILE='aac-48k-stereo-192k-v1'
PLATFORMS={'instagram','facebook','pinterest','youtube'}

def digest(path):
    with Path(path).open('rb') as f:return hashlib.file_digest(f,'sha256').hexdigest()

def inspect(path):
    with av.open(str(path)) as c:
        v=next(iter(c.streams.video),None);a=next(iter(c.streams.audio),None)
        return {'video_codec':v.codec_context.name if v else None,'width':v.width if v else 0,'height':v.height if v else 0,
                'duration':float(c.duration or 0)/av.time_base,'audio_codec':a.codec_context.name if a else None,
                'sample_rate':a.codec_context.sample_rate if a else None,'channels':len(a.codec_context.layout.channels) if a else 0}

def compatible(info):return info['audio_codec']=='aac' and info['sample_rate']==48000 and info['channels']==2

def video_packets(path,guard=lambda:None):
    h=hashlib.sha256();count=0
    with av.open(str(path)) as c:
        for packet in c.demux(video=0):
            if count%48==0:guard()
            if packet.size:h.update(bytes(packet));count+=1
    return {'sha256':h.hexdigest(),'packets':count}

def source(db,video_id):
    with db.connect() as c:r=c.execute('SELECT * FROM generated_videos WHERE id=?',(video_id,)).fetchone()
    if not r:raise KeyError(video_id)
    path=(ROOT/r['media_path']).resolve()
    if not path.is_relative_to((ROOT/'media/generated').resolve()) or not path.is_file():raise ValueError('Owned source file missing or unsafe')
    RightsGate(db).require_commercial_permission(r['source_clip_id'])
    if digest(path)!=r['content_hash']:raise ValueError('Source changed since quality review')
    return r,path

def command(source_path,output):
    if Path(source_path).resolve()==Path(output).resolve():raise ValueError('Never overwrite original media')
    return [ffmpeg(),'-hide_banner','-nostdin','-y','-i',str(source_path),'-map','0:v:0','-map','0:a:0',
            '-c:v','copy','-c:a','aac','-ar','48000','-ac','2','-b:a','192k','-threads','2',
            '-map_metadata','-1','-map_chapters','-1','-movflags','+faststart',str(output)]

def cached(db,video_id,platform):
    if platform not in PLATFORMS:raise ValueError('Unsupported audio compatibility profile')
    row,path=source(db,video_id);info=inspect(path)
    if compatible(info):return {'ready':True,'path':str(path),'source_hash':row['content_hash'],'delivery_hash':row['content_hash'],'original_used':True}
    folder=ROOT/'media/platform-audio'/row['content_hash']/PROFILE;proof=folder/'compatibility.json';output=folder/'video.mp4'
    if proof.exists() and output.exists():
        result=json.loads(proof.read_text(encoding='utf8'))
        if result.get('source_hash')==row['content_hash'] and result.get('video_bitstream_unchanged') is True and digest(output)==result.get('delivery_hash'):
            return result|{'ready':True,'path':str(output)}
    return {'ready':False,'source_hash':row['content_hash'],'profile':PROFILE,'output':str(output)}

def run(service,job,payload,guard):
    row,path=source(service.db,payload['video_id']);found=cached(service.db,payload['video_id'],payload['platform'])
    if found['ready']:return found|{'reused':True}
    info=inspect(path)
    if not info['audio_codec']:raise ValueError('Missing audio cannot be repaired by compatibility conversion')
    folder=Path(found['output']).parent;folder.mkdir(parents=True,exist_ok=True)
    output=folder/'video.mp4';partial=folder/'audio-conversion.partial.mp4';partial.unlink(missing_ok=True)
    service.progress(job['id'],{'stage':'audio-only conversion','video_encoder':'copy','output':str(output)})
    before=video_packets(path,guard);start=time.monotonic()
    execute(command(path,partial),folder,guard,'audio-conversion.log',timeout=600)
    converted=inspect(partial);after=video_packets(partial,guard)
    if not compatible(converted) or before!=after or abs(info['duration']-converted['duration'])>.25 or (info['width'],info['height'])!=(converted['width'],converted['height']):
        partial.unlink(missing_ok=True);raise ValueError('Compatibility validation failed; original preserved and derivative rejected')
    if digest(path)!=row['content_hash']:raise ValueError('Source changed during conversion; derivative rejected')
    guard();partial.replace(output)
    result={'ready':True,'path':str(output),'output':str(output),'source_hash':row['content_hash'],'delivery_hash':digest(output),
            'profile':PROFILE,'original_unchanged':True,'video_bitstream_unchanged':True,'video_packet_proof':before,
            'audio':converted,'seconds':round(time.monotonic()-start,3),'public_enabled':False,'source_review_still_required':True}
    temporary=folder/'compatibility.partial.json';temporary.write_text(json.dumps(result,indent=2),encoding='utf8');temporary.replace(folder/'compatibility.json')
    with service.db.connect() as c:c.execute("UPDATE business_actions SET status='completed' WHERE dedupe_key='studio:publishing-setup:facebook-format'")
    return result
