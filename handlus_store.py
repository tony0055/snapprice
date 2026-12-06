"""Owner-bound Handlus grants and browser metadata in SnapPrice's session database."""
from __future__ import annotations

import hashlib
import hmac
import json
import secrets
import time
from dataclasses import asdict, dataclass, field
from typing import Literal, TypedDict

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from research_service import ResearchError
from storage import Store
from providers.site_catalog import LABELS, Preferences

Failure = Literal['not_connected', 'expired', 'quota', 'unavailable', 'timeout', 'needs_user_action']
MESSAGES = {
    'not_connected': '내 브라우저를 먼저 연결해 주세요.',
    'expired': '연결이 만료됐어요. 브라우저를 다시 연결해 주세요.',
    'quota': 'Handlus 주간 사용 한도에 도달했어요.',
    'unavailable': 'Handlus에서 브라우저 응답을 확인하지 못했어요.',
    'timeout': '브라우저가 제한 시간 안에 응답하지 않았어요.',
    'needs_user_action': '브라우저에서 확인이 필요해요.',
}


class HandlusError(ResearchError):
    def __init__(self, code: Failure, site: str = '') -> None:
        self.site = site
        prefix = LABELS.get(site,site) + ': ' if site else ''
        super().__init__(code, prefix + MESSAGES[code], 504 if code == 'timeout' else 503)


@dataclass(frozen=True, slots=True)
class Registration:
    redirect: str
    client: str
    authorize: str
    token: str
    revoke: str


@dataclass(frozen=True, slots=True, repr=False)
class Grant:
    redirect: str
    access: str
    refresh: str | None
    expires: float


class Browser(TypedDict):
    id: str
    name: str


@dataclass(frozen=True, slots=True)
class Inventory:
    browsers: list[Browser] = field(default_factory=list)
    selector: str = ''
    checked: float | None = None
    error: str | None = None
    batch_size: int = 24


class HandlusStore:
    def __init__(self, store: Store, secret: str | bytes) -> None:
        self.db = store
        key = secret.encode() if isinstance(secret, str) else secret
        self.cipher = AESGCM(hmac.digest(key, b'SnapPrice Handlus grant encryption v1', 'sha256'))
        with store.connect() as db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS handlus_clients(redirect TEXT PRIMARY KEY, reg TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS handlus_pending(
                    owner TEXT PRIMARY KEY REFERENCES sessions ON DELETE CASCADE, digest BLOB NOT NULL,
                    redirect TEXT NOT NULL, verifier BLOB NOT NULL, expires REAL NOT NULL);
                CREATE TABLE IF NOT EXISTS handlus_connections(
                    owner TEXT PRIMARY KEY REFERENCES sessions ON DELETE CASCADE, grant_blob BLOB NOT NULL,
                    selected TEXT, inventory TEXT);
                CREATE TABLE IF NOT EXISTS handlus_sites(
                    owner TEXT PRIMARY KEY REFERENCES sessions ON DELETE CASCADE, preferences TEXT NOT NULL);
            """)

    def seal(self, owner: str, value: bytes) -> bytes:
        nonce = secrets.token_bytes(12)
        return nonce + self.cipher.encrypt(nonce, value, owner.encode())

    def open(self, owner: str, blob: bytes) -> bytes:
        try:
            return self.cipher.decrypt(blob[:12], blob[12:], owner.encode())
        except InvalidTag:
            raise HandlusError('expired') from None

    def registration(self, redirect: str) -> Registration | None:
        with self.db.connect() as db:
            row = db.execute('SELECT reg FROM handlus_clients WHERE redirect=?', (redirect,)).fetchone()
        return Registration(**json.loads(row[0])) if row else None

    def register(self, reg: Registration) -> None:
        with self.db.connect() as db:
            db.execute('INSERT INTO handlus_clients VALUES(?,?)', (reg.redirect, json.dumps(asdict(reg))))

    def pending(self, owner: str, redirect: str, state_verifier: tuple[str, str]) -> None:
        state, verifier = state_verifier
        with self.db.connect() as db:
            db.execute('INSERT OR REPLACE INTO handlus_pending VALUES(?,?,?,?,?)',
                       (owner, hashlib.sha256(state.encode()).digest(), redirect,
                        self.seal('pkce:'+owner, verifier.encode()), time.time()+600))

    def consume(self, owner: str, state: str, redirect: str) -> str | None:
        with self.db.connect() as db:
            row = db.execute('DELETE FROM handlus_pending WHERE owner=? AND digest=? AND redirect=? '
                             'AND expires>? RETURNING verifier', (owner, hashlib.sha256(state.encode()).digest(),
                                                                  redirect, time.time())).fetchone()
        return self.open('pkce:'+owner, row[0]).decode() if row else None

    def connected(self, partition: str) -> bool:
        if not partition.startswith('web:'):
            return False
        with self.db.connect() as db:
            return bool(db.execute('SELECT 1 FROM handlus_connections JOIN sessions ON sessions.id=owner '
                                   'WHERE owner=? AND expires>?', (partition[4:], time.time())).fetchone())

    def grant(self, owner: str) -> Grant:
        with self.db.connect() as db:
            row = db.execute('SELECT grant_blob FROM handlus_connections JOIN sessions ON sessions.id=owner '
                             'WHERE owner=? AND expires>?', (owner, time.time())).fetchone()
        if not row:
            raise HandlusError('not_connected')
        return Grant(**json.loads(self.open(owner, row[0])))

    def save(self, owner: str, grant: Grant, *, refresh: bool = False) -> None:
        blob = self.seal(owner, json.dumps(asdict(grant)).encode())
        with self.db.connect() as db:
            if refresh:
                db.execute('UPDATE handlus_connections SET grant_blob=? WHERE owner=?', (blob, owner))
            else:
                db.execute('INSERT OR REPLACE INTO handlus_connections(owner, grant_blob) VALUES(?,?)', (owner, blob))

    def forget(self, owner: str) -> None:
        with self.db.connect() as db:
            db.execute('DELETE FROM handlus_connections WHERE owner=?', (owner,))
            db.execute('DELETE FROM handlus_pending WHERE owner=?', (owner,))

    def inventory(self, owner: str) -> tuple[Inventory, str | None]:
        with self.db.connect() as db:
            row = db.execute('SELECT inventory,selected FROM handlus_connections WHERE owner=?', (owner,)).fetchone()
        if not row:
            raise HandlusError('not_connected')
        return Inventory(**json.loads(row[0])) if row[0] else Inventory(), row[1]

    def record(self, owner: str, info: Inventory, selected: str | None) -> None:
        with self.db.connect() as db:
            db.execute('UPDATE handlus_connections SET inventory=?, selected=? WHERE owner=?',
                       (json.dumps(asdict(info)), selected, owner))

    def site_preferences(self, partition: str) -> Preferences:
        if not partition.startswith('web:'):
            raise HandlusError('not_connected')
        with self.db.connect() as db:
            row = db.execute('SELECT handlus_sites.preferences FROM handlus_sites JOIN sessions ON sessions.id=owner '
                             'WHERE owner=? AND expires>?', (partition[4:],time.time())).fetchone()
        values = json.loads(row[0]) if row else {}
        return Preferences(tuple(values.get('include',())),tuple(values.get('exclude',())))

    def save_sites(self, owner: str, prefs: Preferences) -> None:
        with self.db.connect() as db:
            db.execute('INSERT OR REPLACE INTO handlus_sites VALUES(?,?)',(owner,json.dumps(asdict(prefs))))
