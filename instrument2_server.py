"""MCP server for the instrument service named "Instrument2".

Run standalone over stdio (the Worker normally launches this as a subprocess):

    uv run instrument2_server.py
"""

from mcp.server.mcpserver import MCPServer

server = MCPServer("Instrument2")


@server.tool()
def measure(sample: str) -> str:
    """Acquire a measurement of a sample on Instrument2."""
    return f"Instrument2 measured {sample}"


if __name__ == "__main__":
    server.run()
