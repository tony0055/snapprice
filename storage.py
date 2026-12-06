"""Single-instance SQLite persistence. Every write uses a bounded transaction."""
import base64
import hashlib
import hmac
import json
import secrets
import sqlite3
import time
from contextlib import contextmanager
from pathlib import Path
DEFAULT_PREFERENCES = {'budget': 30000, 'quantity': 1, 'priority': 'balanced', 'kind': 'product', 'budget_period': 'one_time', 'rules': []}

class SessionSigner:
    """Serverless sessions: each instance has its own /tmp database, so a session id carries an HMAC that any
    instance holding the same secret can check, and the CSRF token is derived from the id instead of stored."""

    def __init__(self, secret):
        self.key = secret.encode()

    def _mac(self, text):
        return base64.urlsafe_b64encode(hmac.new(self.key, text.encode(), hashlib.sha256).digest()).decode().rstrip('=')

    def new_id(self):
        raw = secrets.token_urlsafe(32)
        return raw + '.' + self._mac('id:' + raw)[:32]

    def issued(self, token):
        raw, _, mac = (token or '').partition('.')
        return bool(raw and mac) and hmac.compare_digest(mac, self._mac('id:' + raw)[:32])

    def csrf(self, token):
        return self._mac('csrf:' + token)

class Store:

    def __init__(self, path, signer=None):
        self.path = str(path)
        self.signer = signer
        Path(self.path).parent.mkdir(parents=True, exist_ok=True)
        with self.connect() as db:
            db.execute('PRAGMA journal_mode=WAL')
            db.executescript("""
            CREATE TABLE IF NOT EXISTS sessions(id TEXT PRIMARY KEY, csrf TEXT NOT NULL, expires REAL NOT NULL, preferences TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS comparisons(id TEXT PRIMARY KEY, owner TEXT NOT NULL REFERENCES sessions(id) ON DELETE CASCADE, created REAL NOT NULL, payload TEXT NOT NULL);
            CREATE INDEX IF NOT EXISTS comparisons_owner ON comparisons(owner,created);
            CREATE TABLE IF NOT EXISTS saved(id TEXT PRIMARY KEY, owner TEXT NOT NULL REFERENCES sessions(id) ON DELETE CASCADE, created REAL NOT NULL, payload TEXT NOT NULL);
            CREATE INDEX IF NOT EXISTS saved_owner ON saved(owner,created);
            CREATE TABLE IF NOT EXISTS rate_hits(client TEXT NOT NULL, created REAL NOT NULL, paid INTEGER NOT NULL);
            CREATE INDEX IF NOT EXISTS rate_time ON rate_hits(created);
            CREATE INDEX IF NOT EXISTS rate_client ON rate_hits(client,created);
                        """)

    @contextmanager
    def connect(self):
        db = sqlite3.connect(self.path, timeout=10)
        db.row_factory = sqlite3.Row
        db.execute('PRAGMA foreign_keys=ON')
        try:
            yield db
            db.commit()
        except Exception:
            db.rollback()
            raise
        finally:
            db.close()

    def session(self, token, ttl, create=False):
        now = time.time()
        with self.connect() as db:
            if create:
                db.execute('BEGIN IMMEDIATE')
                db.execute('DELETE FROM sessions WHERE expires < ?', (now,))
            row = db.execute('SELECT * FROM sessions WHERE id=? AND expires>?', (token or '', now)).fetchone()
            if row:
                return (dict(row), False)
            # Serverless: a session another instance issued is admitted here with its derived CSRF token.
            adopt = self.signer is not None and self.signer.issued(token)
            if not create and not adopt:
                return (None, False)
            if db.execute('SELECT count(*) FROM sessions').fetchone()[0] >= 10000:
                raise OverflowError('session capacity')
            if not adopt:
                token = self.signer.new_id() if self.signer else secrets.token_urlsafe(32)
            csrf = self.signer.csrf(token) if self.signer else secrets.token_urlsafe(32)
            db.execute('INSERT OR IGNORE INTO sessions VALUES(?,?,?,?)', (token, csrf, now + ttl, json.dumps(DEFAULT_PREFERENCES)))
            return ({'id': token, 'csrf': csrf, 'expires': now + ttl, 'preferences': json.dumps(DEFAULT_PREFERENCES)}, not adopt)

    def preferences(self, owner, update=None):
        with self.connect() as db:
            db.execute('BEGIN IMMEDIATE')
            value = {**DEFAULT_PREFERENCES, **json.loads(db.execute('SELECT preferences FROM sessions WHERE id=?', (owner,)).fetchone()[0])}
            if update is not None:
                value.update(update)
                db.execute('UPDATE sessions SET preferences=? WHERE id=?', (json.dumps(value), owner))
            return value

    def comparison(self, owner, payload):
        ident = secrets.token_urlsafe(16)
        payload['comparison_id'] = ident
        with self.connect() as db:
            db.execute('BEGIN IMMEDIATE')
            db.execute('INSERT INTO comparisons VALUES(?,?,?,?)', (ident, owner, time.time(), json.dumps(payload)))
            db.execute('DELETE FROM comparisons WHERE owner=? AND id NOT IN (SELECT id FROM comparisons WHERE owner=? ORDER BY created DESC LIMIT 50)',
                (owner,
                    owner))
        return payload

    def history(self, owner):
        with self.connect() as db:
            rows = db.execute('SELECT payload FROM comparisons WHERE owner=? ORDER BY created DESC', (owner,)).fetchall()
        return [{'id': p['comparison_id'],
                'query': p['query'],
                'created_at': p['checked_at'],
                'is_demo': p['is_demo'],
                'summary': p['decision']['headline'],
                'demo_id': p.get('demo_id'), 'decision_request': p.get('decision_request'), 'decision_packet': p.get('decision_packet')} for p in (json.loads(r[0]) for r in rows)]

    def saved(self, owner):
        with self.connect() as db:
            return [json.loads(r[0]) for r in db.execute('SELECT payload FROM saved WHERE owner=? ORDER BY created DESC', (owner,))]

    def save(self, owner, comparison_id, item_id, note):
        from datetime import datetime, timezone
        with self.connect() as db:
            db.execute('BEGIN IMMEDIATE')
            row = db.execute('SELECT payload FROM comparisons WHERE id=? AND owner=?', (comparison_id, owner)).fetchone()
            if not row:
                raise KeyError('comparison')
            comparison = json.loads(row[0])
            item = next((i for i in comparison['decision']['items'] if i['id'] == item_id), None)
            if not item:
                raise KeyError('item')
            existing = db.execute("SELECT payload FROM saved WHERE owner=? AND json_extract(payload,'$.comparison_id')=? AND json_extract(payload,'$.item.id')=?",
                (owner,
                    comparison_id,
                    item_id)).fetchone()
            if existing:
                return json.loads(existing[0])
            if db.execute('SELECT count(*) FROM saved WHERE owner=?', (owner,)).fetchone()[0] >= 100:
                raise OverflowError('saved capacity')
            value = {'id': secrets.token_urlsafe(16),
                'query': comparison['query'],
                'comparison_id': comparison_id,
                'item': item,
                'note': note,
                'is_demo': comparison['is_demo'],
                'decision_request': comparison.get('decision_request'),
                'decision_packet': comparison.get('decision_packet'),
                'saved_at': datetime.now(timezone.utc).isoformat()}
            db.execute('INSERT INTO saved VALUES(?,?,?,?)', (value['id'], owner, time.time(), json.dumps(value)))
            return value

    def delete(self, owner, table, ident=None):
        assert table in ('sessions', 'saved', 'comparisons')
        with self.connect() as db:
            if table == 'sessions':
                cursor = db.execute('DELETE FROM sessions WHERE id=?', (owner,))
            elif ident:
                cursor = db.execute(f'DELETE FROM {table} WHERE owner=? AND id=?', (owner, ident))
            else:
                cursor = db.execute(f'DELETE FROM {table} WHERE owner=?', (owner,))
            return cursor.rowcount
