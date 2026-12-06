import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
EXAMPLE = json.loads((ROOT / 'skills/snapprice/examples/product.json').read_text())

class ToolkitCLI(unittest.TestCase):
    def run_cli(self, raw, *args):
        return subprocess.run([sys.executable, '-m', 'snapprice', 'decide', *args], input=raw, capture_output=True, cwd=ROOT, timeout=10)

    def test_known_total_stdin_and_file(self):
        result = self.run_cli(json.dumps(EXAMPLE).encode())
        self.assertEqual(result.returncode, 0, result.stderr)
        packet = json.loads(result.stdout)['data']
        self.assertEqual(packet['recommendation']['offer_id'], 'water-6')
        self.assertEqual(packet['shortlist'][0]['order_total_krw'], 8000)
        self.assertEqual(packet['provenance']['trust'], 'caller_asserted')
        self.assertEqual(result.stderr, b'')
        result = self.run_cli(b'', '--input', 'skills/snapprice/examples/product.json')
        self.assertEqual(result.returncode, 0)

    def test_invalid_bounded_private_errors(self):
        for raw, code in [(b'{"secret":"PRIVATE_MARKER"', 'invalid_input'), (b'{"mode":"supplied","mode":"search"}', 'invalid_input'), (b'{"x":NaN}', 'invalid_input'), (b'x' * (256*1024+1), 'request_too_large'), (b'{}', 'invalid_input'), (b'\xff', 'invalid_input')]:
            with self.subTest(code=code, size=len(raw)):
                result=self.run_cli(raw)
                self.assertEqual(result.returncode, 2)
                self.assertEqual(json.loads(result.stdout)['code'], code)
                self.assertNotIn(b'PRIVATE_MARKER', result.stdout + result.stderr)
                self.assertNotIn(b'Traceback', result.stdout + result.stderr)
        result=self.run_cli(b'', '--input', '/does-not-exist/PRIVATE_MARKER')
        self.assertEqual(json.loads(result.stdout)['code'], 'input_unavailable')
        self.assertNotIn(b'PRIVATE_MARKER', result.stdout + result.stderr)

    def test_invalid_arguments_do_not_echo_values(self):
        result = subprocess.run([sys.executable, '-m', 'snapprice', 'mcp', '--backend', 'PRIVATE_MARKER'], capture_output=True, cwd=ROOT, timeout=10)
        self.assertEqual(result.returncode, 2)
        self.assertNotIn(b'PRIVATE_MARKER', result.stdout + result.stderr)

    def test_no_network_dotenv_or_local_idempotency(self):
        from unittest.mock import patch
        sys.path.insert(0, str(ROOT))
        from snapprice.local import evaluate
        with patch('socket.socket.connect', side_effect=AssertionError('No network')), patch.dict(os.environ, {'NAVER_CLIENT_ID': 'DO_NOT_USE', 'SNAPPRICE_AGENT_TOKEN': 'DO_NOT_USE'}):
            self.assertEqual(evaluate(EXAMPLE)['status'], 'success')
            self.assertEqual(evaluate({**EXAMPLE, 'mode': 'search'})['code'], 'unsupported_mode')
            self.assertEqual(evaluate({**EXAMPLE, 'idempotency_key': None})['code'], 'invalid_input')

if __name__ == '__main__': unittest.main()
