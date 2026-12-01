"""MCP server for the robot service named "RobotA".

Run standalone over stdio (the Worker normally launches this as a subprocess):

    uv run robot_a_server.py
"""

from mcp.server.mcpserver import MCPServer

server = MCPServer("RobotA")


@server.tool()
def move_to(target: str) -> str:
    """Move RobotA to a target station, e.g. "Instrument1" or "Instrument2"."""
    return f"RobotA moved to {target}"


if __name__ == "__main__":
    server.run()
