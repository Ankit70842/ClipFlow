from datetime import datetime, timezone
import json


class RightsGate:
    """Fail closed: rights are checked independently of any future provider."""
    def __init__(self, db):
        self.db = db

    def require_commercial_permission(self, clip_id: str):
        with self.db.connect() as conn:
            row = conn.execute('''SELECT c.synthetic, p.commercial_reuse, p.commentary_allowed,
                p.evidence, p.expires_at, p.revoked_at,r.status,r.platforms_json,r.restrictions,
                r.permission_id AS current_permission,c.permission_id
                FROM source_clips c LEFT JOIN content_permissions p
                ON p.id=c.permission_id AND p.streamer_id=c.streamer_id
                LEFT JOIN creator_rights r ON r.streamer_id=c.streamer_id WHERE c.id=?''',(clip_id,)).fetchone()
        if not row:
            raise PermissionError('Source clip not found')
        if not (row['commercial_reuse'] and row['commentary_allowed'] and row['evidence'] and row['evidence'].strip() and not row['revoked_at']):
            raise PermissionError('Documented commercial reuse and commentary permission required')
        if row['status'] is not None and (row['status']!='authorized' or row['current_permission']!=row['permission_id'] or row['restrictions'].strip() or 'youtube' not in json.loads(row['platforms_json'])):
            raise PermissionError('Creator permission status or platform restrictions block processing')
        if row['expires_at']:
            try:
                expires = datetime.fromisoformat(row['expires_at'])
                if expires.tzinfo is None or expires <= datetime.now(timezone.utc):
                    raise ValueError('Expired or timezone missing')
            except ValueError:
                raise PermissionError('Permission expired or invalid') from None

    def require_publishable(self, video_id: str):
        # Step 1 has no publishing path, even when a record has valid permission.
        raise PermissionError('Publishing is disabled in Step 1')
