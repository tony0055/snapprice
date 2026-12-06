"""Bounded machine-client leases, replay responses and anonymous usage counters."""
import hashlib
import json
import secrets
import time

class AgentStore:

    def __init__(self, store):
        self.store = store
        with store.connect() as db:
            db.executescript("""
            CREATE TABLE IF NOT EXISTS agent_replays(
              client TEXT NOT NULL, key TEXT NOT NULL, request_hash TEXT NOT NULL,
              claim TEXT NOT NULL, lease REAL NOT NULL, expires REAL NOT NULL,
              response TEXT, PRIMARY KEY(client,key));
            CREATE INDEX IF NOT EXISTS agent_expiry ON agent_replays(expires);
            CREATE TABLE IF NOT EXISTS agent_events(
              id TEXT PRIMARY KEY, client TEXT NOT NULL, kind TEXT NOT NULL,
              created REAL NOT NULL, outcome TEXT NOT NULL, elapsed REAL NOT NULL,
              example INTEGER NOT NULL DEFAULT 0, mode TEXT NOT NULL DEFAULT 'unknown');
            CREATE INDEX IF NOT EXISTS agent_event_client ON agent_events(client,created);
            """)

        with store.connect() as db:
            columns = {row['name'] for row in db.execute('PRAGMA table_info(agent_events)')}
            if 'mode' not in columns:
                db.execute("ALTER TABLE agent_events ADD COLUMN mode TEXT NOT NULL DEFAULT 'unknown'")

    @staticmethod
    def digest(value):
        return hashlib.sha256(value.encode()).hexdigest()

    def admit(self, client, kind, limit):
        now = time.time()
        ident = secrets.token_hex(12)
        with self.store.connect() as db:
            db.execute('BEGIN IMMEDIATE')
            db.execute('DELETE FROM agent_events WHERE created<?', (now - 86400,))
            count = db.execute('SELECT count(*) FROM agent_events WHERE client=? AND kind=? AND created>?', (client, kind, now - 60)).fetchone()[0]
            total = db.execute('SELECT count(*) FROM agent_events').fetchone()[0]
            if count >= limit or total >= 100000:
                return None
            db.execute('INSERT INTO agent_events(id,client,kind,created,outcome,elapsed,example) VALUES(?,?,?,?,?,?,?)', (ident, client, kind, now, 'attempt', 0, 0))
        return ident

    def record(self, event, outcome, elapsed, example=False, mode='unknown'):
        with self.store.connect() as db:
            db.execute('UPDATE agent_events SET outcome=?,elapsed=?,example=?,mode=? WHERE id=?', (outcome, max(0, elapsed), int(example), mode, event))

    def reserve(self, client, key, request_hash):
        now = time.time()
        key = self.digest(key)
        claim = secrets.token_hex(16)
        with self.store.connect() as db:
            db.execute('BEGIN IMMEDIATE')
            db.execute('DELETE FROM agent_replays WHERE expires<?', (now,))
            row = db.execute('SELECT * FROM agent_replays WHERE client=? AND key=?', (client, key)).fetchone()
            if row:
                if row['request_hash'] != request_hash:
                    return ('idempotency_conflict', None)
                if row['response'] is not None:
                    return ('replay', json.loads(row['response']))
                if row['lease'] > now:
                    return ('request_in_progress', None)
                db.execute('UPDATE agent_replays SET claim=?,lease=?,expires=? WHERE client=? AND key=?', (claim, now + 60, now + 86400, client, key))
            else:
                count = db.execute('SELECT count(*) FROM agent_replays WHERE client=?', (client,)).fetchone()[0]
                total = db.execute('SELECT count(*) FROM agent_replays').fetchone()[0]
                if count >= 1000 or total >= 10000:
                    return ('rate_limited', None)
                db.execute('INSERT INTO agent_replays VALUES(?,?,?,?,?,?,NULL)', (client, key, request_hash, claim, now + 60, now + 86400))
        return ('claimed', (client, key, claim))

    def complete(self, reservation, response):
        with self.store.connect() as db:
            db.execute('UPDATE agent_replays SET response=? WHERE client=? AND key=? AND claim=?', (json.dumps(response, ensure_ascii=False, allow_nan=False), *reservation))

    def release(self, reservation):
        with self.store.connect() as db:
            db.execute('DELETE FROM agent_replays WHERE client=? AND key=? AND claim=? AND response IS NULL', reservation)
