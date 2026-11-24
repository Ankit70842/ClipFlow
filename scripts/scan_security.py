"""Scoped, value-redacting secret scan for this local repository and Git history."""
from pathlib import Path
import json
import re
import subprocess

ROOT=Path(__file__).resolve().parents[1]
PATTERN=re.compile(r'sk-proj-[A-Za-z0-9]{20,}|sk-ant-[A-Za-z0-9_-]{20,}|AIza[A-Za-z0-9_-]{35}|AKIA[A-Z0-9]{16}|gh[pous]_[A-Za-z0-9]{36}|sk_live_[A-Za-z0-9]{24,}|xox[bp]-[0-9]{10,}-[A-Za-z0-9-]{20,}|-----BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY-----')


def git(*args):
    return subprocess.run(['git','-c',f'safe.directory={ROOT.as_posix()}',*args],cwd=ROOT,capture_output=True,check=True).stdout


def findings(label,content):
    return [{'location':label,'line':number,'type':'credential pattern (value redacted)'}
            for number,line in enumerate(content.decode('utf-8',errors='ignore').splitlines(),1) if PATTERN.search(line)]


def main():
    results=[]
    files=git('ls-files','--cached','--others','--exclude-standard','-z').decode().split('\0')
    for file in files:
        path=ROOT/file
        if file and path.is_file() and path.suffix not in ('.png','.jpg','.ico'):
            results.extend(findings(file,path.read_bytes()))
    # git grep limits printed subprocess data to matching filenames, never secret values.
    expression=PATTERN.pattern.replace('(?:','(')
    commits=git('rev-list','--all').decode().splitlines()
    for commit in commits:
        result=subprocess.run(['git','-c',f'safe.directory={ROOT.as_posix()}','grep','-I','-l','-E',expression,commit,'--','.'],cwd=ROOT,capture_output=True)
        if result.returncode not in (0,1):
            raise RuntimeError('Git history scan failed')
        for match in result.stdout.decode().splitlines():
            results.append({'location':match,'type':'history credential pattern (value redacted)'})
    report={'files_checked':len([f for f in files if f]),'commits_checked':len(commits),'findings':results}
    print(json.dumps(report,indent=2))
    return int(bool(results))


if __name__=='__main__':
    raise SystemExit(main())
