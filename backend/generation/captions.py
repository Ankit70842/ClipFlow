from pathlib import Path
import re


def clean(text):
    return re.sub(r'\s+',' ',str(text).replace('\\',' ').replace('{','').replace('}','')).strip()


def stamp(seconds):
    cs=max(0,round(seconds*100))
    return f'{cs//360000}:{cs//6000%60:02}:{cs//100%60:02}.{cs%100:02}'


def write_captions(segments,campaign,duration,folder,hook='',commentary=''):
    header=f'''[Script Info]
ScriptType: v4.00+
PlayResX: 1080
PlayResY: 1920
WrapStyle: 0
[V4+ Styles]
Format: Name,Fontname,Fontsize,PrimaryColour,SecondaryColour,OutlineColour,BackColour,Bold,Italic,Underline,StrikeOut,ScaleX,ScaleY,Spacing,Angle,BorderStyle,Outline,Shadow,Alignment,MarginL,MarginR,MarginV,Encoding
Style: Caption,Arial,{campaign.font_size},&H00FFFFFF,&H0000DFFF,&H00101010,&H90000000,-1,0,0,0,100,100,0,0,1,4,1,2,80,80,320,1
Style: Brand,Arial,32,&H00FFFFFF,&H00FFFFFF,&H00101010,&H90000000,0,0,0,0,100,100,0,0,1,2,0,8,65,65,90,1
Style: Editorial,Arial,40,&H00FFFFFF,&H00FFFFFF,&H00101010,&H90000000,-1,0,0,0,100,100,0,0,1,3,0,8,70,70,250,1
[Events]
Format: Layer,Start,End,Style,Name,MarginL,MarginR,MarginV,Effect,Text
'''
    events=[];cues=[]
    def event(start,end,style,text):
        if end>start and text:
            events.append(f'Dialogue: 0,{stamp(start)},{stamp(end)},{style},,0,0,0,,{text}')
    if campaign.captions:
        for segment in segments:
            words=segment.get('words') or [{'start':segment['start'],'end':segment['end'],'word':segment['text']}]
            for i in range(0,len(words),4):
                group=words[i:i+4]
                start=max(0,group[0]['start']);end=min(duration,group[-1]['end'])
                text=' '.join(clean(w['word']) for w in group)
                if not text or end<=start:
                    continue
                karaoke=' '.join(r'{\k'+str(max(1,round((w['end']-w['start'])*100)))+'}'+clean(w['word']) for w in group)
                event(start,end,'Caption',r'{\fad(60,60)\fscx96\fscy96\t(0,100,\fscx100\fscy100)}'+karaoke)
                cues.append({'start':start,'end':end,'text':text})
    # Mandatory campaign identity/disclosure survives even when optional commentary is off.
    brand=' · '.join(filter(None,[campaign.watermark,campaign.attribution,campaign.disclosure]))
    if brand:
        event(0,duration,'Brand',clean(brand))
    if campaign.commentary:
        event(0,min(4,duration),'Editorial',clean(hook))
        if commentary and not campaign.narration:
            # Short sequential cards keep meaningful commentary readable instead of a wall of text.
            words=clean(commentary).split()
            groups=[' '.join(words[i:i+13]) for i in range(0,len(words),13)]
            seconds=max(3,(duration-4)/max(1,len(groups)))
            for i,text in enumerate(groups):
                event(4+i*seconds,min(duration,4+(i+1)*seconds),'Editorial',text)
    path=Path(folder)/'captions.ass'
    path.write_text(header+'\n'.join(events)+'\n',encoding='utf-8')
    return path,cues
