import time
from backend.providers.models import CATEGORIES, Creator, Clip, ProviderBase, page_slice


class SyntheticProvider(ProviderBase):
    id='synthetic'
    def __init__(self,seed=7,count=72,clock=time.time):
        self.seed,self.count,self.clock=seed,count,clock

    def creators(self,cursor=None,limit=100):
        now=self.clock()
        creators=[Creator(external_id=f'creator-{i}',name=f'Synthetic Creator {i+1:02}',
            category=CATEGORIES[i%5],language=('en','hi','es')[i%3],audience=500+i*1700,
            last_active=now-i*600,frequency=3+i%5,growth=.03*(i%4),suitability=.65+(i%4)*.1,
            provenance='synthetic') for i in range(15)]
        return page_slice(creators,cursor,limit)

    def clips(self,cursor=None,limit=100):
        now=self.clock()
        day=int(now//86400)
        creators=self.creators().items
        clips=[]
        for i in range(self.count):
            creator=creators[i%len(creators)]
            published=day*86400-(i%24)*3600-(i*17+self.seed)%3600
            age=max(0,(now-published)/3600)
            velocity=80+(i*791+self.seed*17)%9000
            views=int(200+velocity*age)
            clips.append(Clip(external_id=f'syn-{self.seed}-{day}-{i}',creator=creator,
                title=f'{creator.category.title()} moment {i+1:04} · synthetic',
                url=f'https://synthetic.invalid/clips/{self.seed}-{day}-{i}',published_at=published,
                duration=15+(i*7)%65,views=views,likes=None if i%4==0 else int(views*.04),
                comments=None if i%4==0 else int(views*.002),reliability=1,provenance='synthetic'))
        return page_slice(clips,cursor,limit)

    def recent_streams(self,external_id):
        return ({'id':f'synthetic-stream-{external_id}','synthetic':True,'started_at':int(self.clock()//86400)*86400},)

    def authorization(self):
        return {'source_access':'synthetic fixture','commercial_reuse':'fixture only; per-creator rights remain separate','live_tested':False}
