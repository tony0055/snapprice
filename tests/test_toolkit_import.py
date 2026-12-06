import json
from pathlib import Path
import subprocess
import sys
import unittest
ROOT=Path(__file__).resolve().parents[1]
FIXTURE={'items':[{'product_id':'synthetic-1','title':'합성 테스트 차','price':2500,'url':'https://example.com/synthetic/tea'}]}

class ToolkitImport(unittest.TestCase):
    def invoke(self,payload,source='kskill-naver'):
        return subprocess.run([sys.executable,'-m','snapprice','import','--source',source,'--target','차','--quantity','2','--budget','10000'],input=json.dumps(payload).encode(),capture_output=True,cwd=ROOT,timeout=10)

    def test_import_then_decide_preserves_unknown(self):
        for source in ('kskill-naver','kskill-coupang'):
            with self.subTest(source=source):
                converted=self.invoke(FIXTURE,source)
                self.assertEqual(converted.returncode,0,converted.stderr)
                payload=json.loads(converted.stdout)
                self.assertEqual(payload['mode'],'supplied')
                self.assertEqual(payload['offers'][0]['shipping'],{'fee_krw':None,'scope':'unknown'})
                self.assertIsNone(payload['offers'][0]['quantity'])
                self.assertEqual(json.loads(converted.stderr)['imported_count'],1)
                result=subprocess.run([sys.executable,'-m','snapprice','decide'],input=converted.stdout,capture_output=True,cwd=ROOT,timeout=10)
                self.assertEqual(result.returncode,0,result.stderr)
                self.assertEqual(json.loads(result.stdout)['data']['status'],'needs_verification')

    def test_no_valid_rows_has_no_request_stdout(self):
        result=self.invoke({'items':[]})
        self.assertEqual(result.returncode,2)
        self.assertEqual(result.stdout,b'')
        self.assertEqual(json.loads(result.stderr)['code'],'invalid_input')

if __name__=='__main__': unittest.main()
