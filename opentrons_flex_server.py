"""MCP server for the instrument service named "Opentrons Flex".

Run standalone over stdio (the Worker normally launches this as a subprocess):

    uv run opentrons_flex_server.py
"""

from mcp.server.mcpserver import MCPServer

server = MCPServer("Opentrons Flex")


@server.tool()
def measure(sample: str) -> str:
    """Acquire a measurement of a sample on Opentrons Flex."""
    return f"Opentrons Flex measured {sample}"


if __name__ == "__main__":
    server.run()
