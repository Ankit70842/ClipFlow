import shutil
import time
from backend.generation.campaigns import MEDIA
from backend.providers.local import safe_root


def cleanup_temporary(db):
    root=MEDIA/'temp'
    if not root.exists(): return
    safe_root(root,MEDIA)
    with db.connect() as conn:
        inactive={r[0] for r in conn.execute("SELECT id FROM processing_jobs WHERE status IN('completed','cancelled','failed') LIMIT 2000")}
    for folder in list(root.iterdir())[:2000]:
        if folder.name in inactive and folder.is_dir() and not folder.is_symlink() and not (hasattr(folder,'is_junction') and folder.is_junction()):
            resolved=folder.resolve()
            if resolved.is_relative_to(root.resolve()): shutil.rmtree(resolved)
    batches=root/'submission-batches'
    if batches.exists():
        safe_root(batches,MEDIA)
        for path in list(batches.glob('*.zip'))[:500]:
            if path.is_file() and not path.is_symlink() and time.time()-path.stat().st_mtime>86400: path.unlink()
