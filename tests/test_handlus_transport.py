"""Transport-level local HTTP: verify real form encoding and the absolute stream deadline."""
import threading
import time
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs

import pytest

from handlus_store import HandlusError
from providers.handlus_client import Window, wire


@contextmanager
def endpoint():
    stop = threading.Event()
    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            body = self.rfile.read(int(self.headers.get('Content-Length', '0'))).decode()
            if self.path == '/token':
                params=parse_qs(body)
                if self.headers.get_content_type()!='application/x-www-form-urlencoded' or params!={'code':['a+b&c']}:
                    self.send_error(415)
                    return
                self.send_response(200)
                self.end_headers()
                self.wfile.write(b'{"accepted":true}')
                return
            self.send_response(200)
            self.send_header('Content-Type','text/event-stream')
            self.end_headers()
            self.wfile.write(b': keepalive\n\n')
            self.wfile.flush()
            stop.wait(timeout=3)

        def log_message(self, *args):
            return

    with ThreadingHTTPServer(('127.0.0.1',0),Handler) as server:
        thread=threading.Thread(target=server.serve_forever,kwargs={'poll_interval':0.02})
        thread.start()
        try:
            yield f'http://127.0.0.1:{server.server_port}'
        finally:
            stop.set()
            server.shutdown()
            thread.join()


def test_real_form_body_and_content_type_reach_oauth_endpoint():
    with endpoint() as base:
        body,_=wire(base+'/token',Window(time.monotonic()+2),form=True,params={'code':'a+b&c'})
    assert body=={'accepted':True}


def test_heartbeat_does_not_extend_absolute_mcp_deadline():
    with endpoint() as base, pytest.raises(HandlusError) as caught:
        wire(base+'/mcp',Window(time.monotonic()+0.25),rpc_id=1)
    assert caught.value.code=='timeout'
