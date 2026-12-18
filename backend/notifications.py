import hashlib
import json
import subprocess
import time
from pathlib import Path


class Notifications:
    def __init__(self,business,port): self.business,self.port=business,port

    def local(self,title,text):
        script=Path(__file__).resolve().parents[1]/'scripts/notify.ps1'
        subprocess.Popen(['powershell.exe','-NoProfile','-STA','-WindowStyle','Hidden','-ExecutionPolicy','Bypass','-File',str(script),'-Port',str(self.port),'-Title',title,'-Message',text[:240]],
            creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0),stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)

    def deliver_jobs(self):
        with self.business.db.connect() as c:
            c.execute("UPDATE job_notifications SET status='failed',last_error='Delivery interrupted at retry limit' WHERE status IN ('pending','sending') AND attempts>=3")
            rows=[dict(r) for r in c.execute("SELECT n.*,coalesce(v.media_path,d.output_path) AS media_path,m.result_json FROM job_notifications n LEFT JOIN generated_videos v ON v.job_id=n.job_id LEFT JOIN download_jobs d ON d.job_id=n.job_id LEFT JOIN maintenance_jobs m ON m.job_id=n.job_id WHERE n.status IN ('pending','sending') AND n.attempts<3 ORDER BY n.updated_at LIMIT 10")]
        for row in rows:
            title='ClipFlow job '+row['event']
            output=row['media_path'] or json.loads(row['result_json'] or '{}').get('output')
            text='Job '+row['job_id']+'. '+('Output: '+output if output else 'Open ClipFlow for the output or failure details.')
            with self.business.db.connect() as c:
                claimed=c.execute("UPDATE job_notifications SET status='sending',attempts=attempts+1,updated_at=? WHERE job_id=? AND event=? AND attempts=?",(time.time(),row['job_id'],row['event'],row['attempts'])).rowcount
            if not claimed:continue
            channel='local'
            try:
                social=getattr(self,'social',None);sent=False
                # A prior sending marker means an external outcome is ambiguous.
                # Never resend that Telegram message; use local fallback instead.
                if row['status']=='pending' and row['channel'] is None and social and social.studio.governor.policy().telegram_alerts:
                    with self.business.db.connect() as c:
                        connection=c.execute("SELECT * FROM social_connections WHERE platform='telegram' AND status='identity_verified' ORDER BY checked_at DESC LIMIT 1").fetchone()
                        if connection:c.execute('UPDATE job_notifications SET channel=? WHERE job_id=? AND event=?',('telegram',row['job_id'],row['event']))
                    if connection:
                        try:social.telegram_message(connection,title+'\n'+text);sent=True;channel='telegram'
                        except Exception:pass
                if not sent:self.local(title,text)
                with self.business.db.connect() as c:c.execute("UPDATE job_notifications SET status='delivered',channel=?,last_error=NULL,updated_at=? WHERE job_id=? AND event=?",(channel,time.time(),row['job_id'],row['event']))
            except Exception as error:
                with self.business.db.connect() as c:c.execute('UPDATE job_notifications SET status=?,last_error=?,updated_at=? WHERE job_id=? AND event=?',('failed' if row['attempts']+1>=3 else 'pending',type(error).__name__,time.time(),row['job_id'],row['event']))

    def tick(self):
        self.deliver_jobs()
        if not self.business.settings().notifications_enabled: return
        with self.business.db.connect() as conn:
            actions=[tuple(r) for r in conn.execute("SELECT dedupe_key,instruction FROM business_actions WHERE status='open' ORDER BY dedupe_key LIMIT 200")]
            notices=[tuple(r) for r in conn.execute("SELECT dedupe_key,details FROM intervention_notices WHERE status='open' ORDER BY dedupe_key LIMIT 100")]
            previous=conn.execute('SELECT * FROM notification_delivery').fetchone()
        current=hashlib.sha256(json.dumps([actions,notices]).encode()).hexdigest()
        if current==previous['fingerprint'] or time.time()-previous['sent_at']<3600: return
        if actions or notices:
            script=Path(__file__).resolve().parents[1]/'scripts/notify.ps1'
            subprocess.Popen(['powershell.exe','-NoProfile','-WindowStyle','Hidden','-ExecutionPolicy','Bypass','-File',str(script),'-Port',str(self.port),'-Count',str(len(actions)+len(notices))],
                creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0),stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
        with self.business.db.connect() as conn: conn.execute('UPDATE notification_delivery SET fingerprint=?,sent_at=? WHERE id=1',(current,time.time()))
