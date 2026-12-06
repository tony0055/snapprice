"""Durable, transactional single-instance request and provider budgets."""
import hashlib
import os
import tempfile
import time
from storage import Store

class UsageGuard:

    def __init__(self, per_ip_per_minute=0, per_ip_per_day=0, server_key_per_day=0, store=None):
        self.per_ip_per_minute = per_ip_per_minute or int(os.getenv('SNAPPRICE_RATE_PER_MIN', '20'))
        self.per_ip_per_day = per_ip_per_day or int(os.getenv('SNAPPRICE_RATE_PER_DAY', '200'))
        self.server_key_per_day = server_key_per_day or int(os.getenv('SNAPPRICE_SERVER_BUDGET_PER_DAY', '1000'))
        self._temp = None
        if store is None:
            self._temp = tempfile.TemporaryDirectory(prefix='snapprice-budget-')
            store = Store(self._temp.name + '/budget.sqlite')
        self.store = store

    def check_and_consume(self, client_id, paid=True):
        now = time.time()
        client = hashlib.sha256(client_id.encode()).hexdigest()
        with self.store.connect() as db:
            db.execute('BEGIN IMMEDIATE')
            db.execute('DELETE FROM rate_hits WHERE created<?', (now - 86400,))
            minute, day = db.execute('SELECT COALESCE(SUM(created>?),0),count(*) FROM rate_hits WHERE client=?', (now - 60, client)).fetchone()
            used, total = db.execute('SELECT COALESCE(SUM(paid),0), count(*) FROM rate_hits').fetchone()
            if total >= 100000:
                return (False, '오늘 서비스 요청 한도에 도달했습니다.', 3600)
            if minute >= self.per_ip_per_minute:
                return (False, '요청이 너무 잦습니다. 잠시 후 다시 시도해주세요.', 60)
            if day >= self.per_ip_per_day or (paid and used >= self.server_key_per_day):
                return (False, '오늘 사용할 수 있는 요청 한도에 도달했습니다.', 3600)
            db.execute('INSERT INTO rate_hits VALUES(?,?,?)', (client, now, int(paid)))
        return (True, '', 0)

    def snapshot(self):
        with self.store.connect() as db:
            used = db.execute('SELECT COALESCE(SUM(paid),0) FROM rate_hits WHERE created>?', (time.time() - 86400,)).fetchone()[0]
        return {'per_ip_per_minute': self.per_ip_per_minute,
            'per_ip_per_day': self.per_ip_per_day,
            'server_key_per_day': self.server_key_per_day,
            'server_calls_today': used,
            'server_calls_remaining': max(0,
                self.server_key_per_day - used)}

def client_identity(request):
    # Only explicitly configured ProxyFix hops may alter remote_addr.
    return request.remote_addr or 'unknown'
