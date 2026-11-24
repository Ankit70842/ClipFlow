from datetime import datetime, timezone


class RightsGate:
    """Fail closed: rights are checked independently of any future provider."""
    def __init__(self, db):
        self.db = db

    def require_commercial_permission(self, clip_id: str):
        with self.db.connect() as conn:
            row = conn.execute('''SELECT c.synthetic, p.commercial_reuse, p.commentary_allowed,
                p.evidence, p.expires_at, p.revoked_at
                FROM source_clips c LEFT JOIN content_permissions p
                ON p.id=c.permission_id AND p.streamer_id=c.streamer_id WHERE c.id=?''',(clip_id,)).fetchone()
        if not row:
            raise PermissionError('Source clip not found')
        if not (row['commercial_reuse'] and row['commentary_allowed'] and row['evidence'] and row['evidence'].strip() and not row['revoked_at']):
            raise PermissionError('Documented commercial reuse and commentary permission required')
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
