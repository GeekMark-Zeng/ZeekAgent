"""The generic MCP stdio transport remains usable independently of browser integration."""

import shutil
import sys

import pytest

from zeekagent.modules.capabilities.mcp.internal.integrations.mcp_rounds import ManagedMcpClient
from zeekagent.modules.capabilities.mcp.internal.integrations.mcp_session import McpSession
from zeekagent.modules.capabilities.mcp.internal.integrations.native_mcp import (
    NativeMcpChannel,
    NativeMcpSpec,
    NativeMcpTransport,
)


@pytest.mark.skipif(sys.platform != "win32", reason="Windows native MCP boundary")
async def test_generic_native_mcp_executes_a_tool_and_cleans_its_owned_process(tmp_path):
    root, runtime, data = (tmp_path / name for name in ("snapshot", "runtime", "service"))
    root.mkdir()
    runtime.mkdir()
    script = runtime / "server.cjs"
    script.write_text(
        "const rl=require('node:readline').createInterface({input:process.stdin});"
        "rl.on('line',line=>{const q=JSON.parse(line);if(q.id===undefined)return;"
        "let result;if(q.method==='initialize')result={protocolVersion:q.params.protocolVersion,"
        "capabilities:{tools:{}},serverInfo:{name:'isolated-test',version:'1'}};"
        "else if(q.method==='tools/list')result={tools:[{name:'echo',description:'Return text',"
        "inputSchema:{type:'object',properties:{text:{type:'string'}},required:['text']}}]};"
        "else if(q.method==='tools/call')result={content:[{type:'text',"
        "text:q.params.arguments.text}]};else result={};"
        "process.stdout.write(JSON.stringify({jsonrpc:'2.0',id:q.id,result})+'\\n');});"
    )
    node = shutil.which("node")
    assert node
    channel = NativeMcpChannel(NativeMcpSpec(root, data, (node, str(script)), (runtime,)))

    async def authorize():
        pass

    actor = McpSession(ManagedMcpClient(NativeMcpTransport(channel, authorize), timeout=10))
    try:
        await actor.start()
        result = await actor.invoke("echo", {"text": "generic MCP preserved"}, "echo-call")
        assert result.status == "success"
        assert "generic MCP preserved" in str(result.content)
    finally:
        await actor.close()
    assert not list((data / "mcp-sandboxes").iterdir())
    assert list(root.iterdir()) == []
