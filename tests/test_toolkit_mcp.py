import asyncio
import json
from pathlib import Path
import sys
import unittest
import zipfile

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from snapprice.mcp import LocalMCP

class ToolkitMCP(unittest.TestCase):
    def test_local_schema_and_missing_mode(self):
        async def scenario():
            server=LocalMCP()
            tools=await server.list_tools()
            decision=next(tool for tool in tools if tool.name=='snapprice_decide')
            self.assertEqual(decision.input_schema['properties']['mode'],{'const':'supplied'})
            self.assertNotIn('idempotency_key',decision.input_schema['properties'])
            for payload in ({}, {'mode':'unknown'}, {'idempotency_key':None}):
                response=await server.call_tool('snapprice_decide',payload)
                self.assertTrue(response.is_error)
                self.assertEqual(response.structured_content['code'],'invalid_input')
            response=await server.call_tool('snapprice_decide',{'mode':'search'})
            self.assertTrue(response.is_error)
            self.assertEqual(response.structured_content['code'],'unsupported_mode')
        asyncio.run(scenario())

    def test_download_is_exact_skill_without_other_files(self):
        expected={'snapprice/SKILL.md','snapprice/examples/product.json','snapprice/examples/service.json'}
        with zipfile.ZipFile(ROOT/'static/downloads/snapprice-skill.zip') as archive:
            self.assertEqual(set(archive.namelist()),expected)
            for name in expected:
                self.assertEqual(archive.read(name),(ROOT/'skills'/name).read_bytes())
                self.assertEqual(archive.getinfo(name).date_time,(2026,1,1,0,0,0))

if __name__=='__main__': unittest.main()
