"""Modular MCP servers for FasalSetu AI."""

from __future__ import annotations

import os
import sys
from pathlib import Path
from typing import Any

from mcp import StdioServerParameters

BASE_DIR = Path(__file__).resolve().parent.parent


def get_mcp_server_params(server_module: str) -> StdioServerParameters:
    """Build stdio launch parameters using the active Python executable (`sys.executable`)."""
    env = os.environ.copy()
    existing_pp = env.get("PYTHONPATH", "")
    root_str = str(BASE_DIR)
    env["PYTHONPATH"] = f"{root_str}{os.pathsep}{existing_pp}" if existing_pp else root_str
    return StdioServerParameters(
        command=sys.executable,
        args=["-m", f"mcp_servers.{server_module}"],
        cwd=root_str,
        env=env,
    )


def get_adk_stdio_connection_params(server_module: str, timeout: float = 5.0) -> Any:
    """Build ADK StdioConnectionParams with timeout capped at <= 5 seconds."""
    from google.adk.tools.mcp_tool.mcp_toolset import StdioConnectionParams

    return StdioConnectionParams(
        server_params=get_mcp_server_params(server_module),
        timeout=min(float(timeout), 5.0),
    )
