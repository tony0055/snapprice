"""Explicit local or legacy HTTP stdio backend."""
try:
    from ._core.mcp_server import SnapPriceMCP, RESEARCH_SCHEMAS, failure
except ModuleNotFoundError as exc:
    if exc.name != 'snapprice._core':
        raise
    from mcp_server import SnapPriceMCP, RESEARCH_SCHEMAS, failure
from .local import LocalBridge
from mcp_types import CallToolResult, TextContent
import json

class LocalMCP(SnapPriceMCP):
    def __init__(self):
        super().__init__(bridge=LocalBridge())

    async def list_tools(self):
        tools = [tool for tool in await super().list_tools() if tool.name not in RESEARCH_SCHEMAS]
        for tool in tools:
            if tool.name == 'snapprice_decide':
                tool.input_schema['properties'].pop('idempotency_key', None)
                tool.input_schema['properties']['mode'] = {'const': 'supplied'}
                tool.description = '확보한 상품·서비스 후보의 조건부 비교. 네트워크 조회·저장·구매 없음. mode=supplied 필수.'
        return tools

    async def call_tool(self, name, arguments, context=None):
        if name in RESEARCH_SCHEMAS:
            result = failure('unsupported_backend')
            return CallToolResult(content=[TextContent(type='text', text=json.dumps(result, ensure_ascii=False))], structured_content=result, is_error=True)
        # Reject even explicit null; local calls have no replay store.
        if isinstance(arguments, dict) and 'idempotency_key' in arguments:
            arguments = None
        return await super().call_tool(name, arguments, context)


def run(backend):
    server = LocalMCP() if backend == 'local' else SnapPriceMCP()
    server.run(transport='stdio')
