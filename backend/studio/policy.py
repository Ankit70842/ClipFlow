from datetime import datetime, timezone, timedelta
import csv
import io
import os
import subprocess
import time
from pydantic import BaseModel, ConfigDict, Field

IST = timezone(timedelta(hours=5, minutes=30))


def configured_owner_email():
    return os.environ.get('CLIPFLOW_OWNER_EMAIL', '').strip().lower()


def require_owner_email():
    email = configured_owner_email()
    if not email:
        raise ValueError('Set CLIPFLOW_OWNER_EMAIL to use owner-only Google workflows')
    return email


class Policy(BaseModel):
    model_config = ConfigDict(extra='forbid')
    personal_email: str = Field(default_factory=configured_owner_email)
    dry_run: bool = True
    public_enabled: bool = False
    monthly_cap_paise: int = Field(default=0, ge=0, le=50000)
    daily_shorts: int = Field(default=2, ge=0, le=2)
    pause_during_gaming: bool = True
    game_processes: list[str] = Field(default_factory=lambda: ['VALORANT-Win64-Shipping.exe','FC26.exe','cs2.exe','r5apex.exe','FortniteClient-Win64-Shipping.exe'], max_length=40)
    max_job_seconds: int = Field(default=1800, ge=30, le=10800)
    max_daily_seconds: int = Field(default=3600, ge=60, le=14400)
    minimum_free_mb: int = Field(default=2048, ge=1024, le=102400)
    telegram_alerts: bool = False
    weekly_reports: bool = True


class Governor:
    def __init__(self, db, clock=time.time):
        self.db, self.clock = db, clock
        self._gaming = (0, [])

    def policy(self):
        with self.db.connect() as c:
            return Policy.model_validate_json(c.execute('SELECT config_json FROM studio_policy').fetchone()[0])

    def save(self, policy):
        current=self.policy()
        if policy.public_enabled!=current.public_enabled or policy.dry_run!=current.dry_run:
            raise ValueError('Initial public configuration is not approved; dry-run remains mandatory')
        owner_email = configured_owner_email()
        if (owner_email and policy.personal_email.lower() != owner_email) or (not owner_email and policy.personal_email):
            raise ValueError('Only CLIPFLOW_OWNER_EMAIL is permitted; configure it before setting an owner account')
        with self.db.connect() as c:
            c.execute('UPDATE studio_policy SET config_json=?', (policy.model_dump_json(),))
        return policy.model_dump()

    def day(self):
        return datetime.fromtimestamp(self.clock(), IST).strftime('%Y-%m-%d')

    def reserve(self, key, kind='short', conn=None):
        from contextlib import nullcontext
        with (nullcontext(conn) if conn is not None else self.db.connect()) as c:
            if conn is None: c.execute('BEGIN IMMEDIATE')
            if c.execute('SELECT 1 FROM studio_slots WHERE request_key=?', (key,)).fetchone():
                return
            limit = self.policy().daily_shorts
            used = c.execute('SELECT count(*) FROM studio_slots WHERE day=? AND kind=?', (self.day(), kind)).fetchone()[0]
            if used >= (limit if kind in ('short','publish_short') else 1):
                raise ValueError('Shared daily two-Short production limit reached' if kind=='short' else 'Initial daily one-long-video production limit reached')
            c.execute('INSERT INTO studio_slots VALUES(?,?,?,?)', (key, self.day(), kind, self.clock()))
            if conn is None: c.commit()

    def spend(self, key, paise, evidence=''):
        if isinstance(paise, bool) or not isinstance(paise, int) or paise < 0:
            raise ValueError('Cost must be nonnegative integer paise')
        month = self.day()[:7]
        with self.db.connect() as c:
            c.execute('BEGIN IMMEDIATE')
            old = c.execute('SELECT paise FROM studio_spend WHERE request_key=?',(key,)).fetchone()
            if old:
                if old[0] != paise: raise ValueError('Cost key already used for a different amount')
                return
            if paise and len(evidence.strip()) < 20:
                raise ValueError('Paid software/API use requires recorded user purchase approval')
            used = c.execute('SELECT coalesce(sum(paise),0) FROM studio_spend WHERE month=?',(month,)).fetchone()[0]
            if used + paise > self.policy().monthly_cap_paise:
                raise ValueError('Monthly software/API spending cap would be exceeded')
            c.execute('INSERT INTO studio_spend VALUES(?,?,?,?,?)',(key,month,paise,evidence,self.clock()))
            c.commit()

    def gaming(self):
        if not self.policy().pause_during_gaming or os.name != 'nt': return []
        if self.clock() - self._gaming[0] < 5: return self._gaming[1]
        try:
            r = subprocess.run(['tasklist.exe','/FO','CSV','/NH'],capture_output=True,text=True,timeout=5,
                creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0),check=True)
            running = {row[0].lower() for row in csv.reader(io.StringIO(r.stdout)) if row}
            games = [p for p in self.policy().game_processes if p.lower() in running]
        except (OSError, subprocess.SubprocessError):
            raise InterruptedError('Cannot inspect gaming processes; heavy processing held safely') from None
        self._gaming = (self.clock(), games)
        return games

    def heavy(self):
        if self.gaming(): raise InterruptedError('Gaming detected; heavy processing is deferred')
