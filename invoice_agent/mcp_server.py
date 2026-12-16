"""MCP server over stdio. Exposes the same read-only tools the built-in agent uses."""
from mcp.server.mcpserver import MCPServer

from .tools import TOOLS

server = MCPServer("invoice-agent")
for tool in TOOLS:
    server.tool()(tool)

if __name__ == "__main__":
    server.run("stdio")
