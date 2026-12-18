import json
from pathlib import Path
import re
import shutil
from backend.generation.media import run,probe,MediaError
from backend.generation.campaigns import asset_path


def detect_facecam(source,folder,guard):
    """Conservative sampled-face heuristic; a configured rectangle always takes precedence."""
    try:
        import cv2,numpy as np
    except ImportError:
        return None,'face detector unavailable; blurred fit'
    raw=Path(folder)/'faces.rgb'
    run(['-i',source,'-t',30,'-vf','fps=1/8,scale=640:360','-pix_fmt','rgb24','-frames:v',4,'-f','rawvideo',raw],folder,guard)
    data=raw.read_bytes();size=640*360*3
    from backend.generation.ai import MODELS
    model=MODELS/'face_detection_yunet.onnx'
    if not model.is_file():
        return None,'face detector unavailable; blurred fit'
    detector=cv2.FaceDetectorYN.create(str(model),'',(640,360),.85,.3,20)
    faces=[]
    for i in range(0,len(data)-size+1,size):
        frame=np.frombuffer(data[i:i+size],dtype=np.uint8).reshape(360,640,3)
        _,detections=detector.detect(cv2.cvtColor(frame,cv2.COLOR_RGB2BGR))
        for detection in detections if detections is not None else []:
            x,y,w,h=map(float,detection[:4])
            # Webcam faces are normally near an edge; avoid interpreting central gameplay heads as a webcam.
            if x<190 or x>390:
                faces.append((max(0,x-w*.55)/640,max(0,y-h*.5)/360,min(1,w*2.1/640),min(1,h*2/360)))
    if len(faces)<2:
        return None,'no stable edge face; blurred fit'
    x,y,w,h=faces[0]
    return (x,y,min(w,1-x),min(h,1-y)),'sampled edge-face detection'


def render(source,audio,campaign,start,duration,info,folder,guard):
    args=['-ss',start,'-i',source,'-i',audio]
    filters=[]
    face,face_note=(campaign.facecam,'campaign rectangle') if campaign.facecam else (None,'not requested')
    if campaign.layout=='auto' and not face:
        face,face_note=detect_facecam(source,folder,guard)
    layout=('split' if face else 'blur') if campaign.layout=='auto' else campaign.layout
    if layout=='split' and not face:
        raise MediaError('Split layout requires a facecam rectangle or a stable detected face')
    if layout=='crop':
        filters.append('[0:v]scale=1080:1920:force_original_aspect_ratio=increase,crop=1080:1920,setsar=1[v0]')
    elif layout=='split':
        x,y,w,h=face
        iw,ih=info['width'],info['height']
        filters.extend(['[0:v]split=2[game][cam]',
            f'[cam]crop={max(2,int(w*iw)//2*2)}:{max(2,int(h*ih)//2*2)}:{int(x*iw)//2*2}:{int(y*ih)//2*2},scale=1080:540:force_original_aspect_ratio=increase,crop=1080:540[face]',
            '[game]scale=1080:1380:force_original_aspect_ratio=increase,crop=1080:1380[play]',
            '[face][play]vstack=inputs=2,setsar=1[v0]'])
    else:
        filters.extend(['[0:v]split=2[bg][fg]',
            '[bg]scale=1080:1920:force_original_aspect_ratio=increase,crop=1080:1920,gblur=sigma=24[back]',
            '[fg]scale=1080:1920:force_original_aspect_ratio=decrease[front]',
            '[back][front]overlay=(W-w)/2:(H-h)/2,setsar=1[v0]'])
    last='v0'
    if campaign.logo:
        logo=Path(folder)/('logo'+Path(campaign.logo).suffix)
        shutil.copyfile(asset_path(campaign.logo),logo)
        args+=['-i',logo]
        filters.extend(['[2:v]scale=160:-2[logo]',f'[{last}][logo]overlay=W-w-55:140[vlogo]'])
        last='vlogo'
    filters.append(f"[{last}]ass=filename=captions.ass,fps=30,format=yuv420p[vout]")
    filters.append('[1:a]loudnorm=I=-16:TP=-1.5:LRA=11,aresample=48000[aout]')
    graph=';'.join(filters)
    output=Path(folder)/'output.mp4'
    base=args+['-filter_complex_threads','2','-filter_complex',graph,'-map','[vout]','-map','[aout]','-t',duration,
        '-c:a','aac','-b:a','160k','-movflags','+faststart','-map_metadata','-1']
    try:
        run(base+['-c:v','h264_nvenc','-preset','p4','-rc','vbr','-cq','23','-b:v','5M',output],folder,guard)
        encoder='h264_nvenc'
    except MediaError as error:
        from backend.generation.media import Interrupted
        if isinstance(error,Interrupted):
            raise
        run(base+['-c:v','libx264','-preset','veryfast','-crf','23','-threads','4',output],folder,guard)
        encoder='libx264 (NVENC fallback)'
    return output,encoder,{'layout':layout,'facecam':face,'facecam_basis':face_note,'audio_target_lufs':-16}


def quality_check(path,campaign,duration,cues,metadata,folder,guard):
    info=probe(path)
    log=run(['-i',path,'-vf','blackdetect=d=0.5:pix_th=0.10','-af','volumedetect','-f','null','-'],folder,guard)
    errors=[]
    if (info['width'],info['height'])!=(1080,1920):
        errors.append('dimensions')
    if not info['audio'] or 'max_volume: -inf' in log:
        errors.append('missing_or_silent_audio')
    peaks=re.findall(r'max_volume: ([-\d.]+) dB',log)
    if peaks and float(peaks[-1])<-55:
        errors.append('inaudible_audio')
    black=sum(float(v) for v in re.findall(r'black_duration:([\d.]+)',log))
    if black>max(.75,info['duration']*.03):
        errors.append('black_frames')
    if not campaign.min_duration-.1<=info['duration']<=campaign.max_duration+.15 or abs(info['duration']-duration)>.25:
        errors.append('campaign_duration')
    if campaign.captions and campaign.require_speech and not cues:
        errors.append('missing_subtitles')
    if any(c['start']<0 or c['end']>duration+.1 or c['end']<=c['start'] or not c['text'].strip() for c in cues):
        errors.append('broken_subtitle_timing')
    if not campaign.commentary and metadata.get('commentary'):
        errors.append('prohibited_commentary')
    if campaign.commentary and not metadata.get('commentary','').strip():
        errors.append('missing_commentary')
    if len(metadata.get('hook','').split())>8:
        errors.append('unreadable_hook')
    if any(v and v not in metadata['description'] for v in (campaign.attribution,campaign.disclosure)):
        errors.append('missing_attribution_or_disclosure')
    if any('#'+v.lstrip('#') not in metadata['description'] for v in campaign.hashtags):
        errors.append('missing_campaign_hashtags')
    if not (Path(folder)/'captions.ass').is_file():
        errors.append('missing_overlay_manifest')
    return {'passed':not errors,'errors':errors,'media':info,'black_seconds':round(black,3),'decoded_full_output':True,
        'subtitle_cues':len(cues),'campaign_compliance':not errors,'editorial_review_required':True}
