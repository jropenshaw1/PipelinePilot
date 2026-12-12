"""ADR-019: the MCP server starts on the mcp 2.x SDK and serves its tools.

Starts mcp_server/server.py as a real subprocess over stdio, the way Claude
Desktop does, and talks to it with the SDK's own stdio client. The server uses
a disposable database through PIPI_MCP_DB_PATH and a configuration path that
does not exist, so the owner's database and pipelinepilot.config are never read.
"""

import asyncio
import json
import os
import sys
from pathlib import Path

import pytest

import database

pytest.importorskip("mcp.client.stdio")
from mcp import ClientSession, StdioServerParameters  # noqa: E402
from mcp.client.stdio import stdio_client  # noqa: E402

REPOSITORY_ROOT = Path(__file__).resolve().parent
SERVER = REPOSITORY_ROOT / "mcp_server" / "server.py"

EXPECTED_TOOLS = {
    "pipi_query_pipeline",
    "pipi_get_opportunity",
    "pipi_get_dashboard",
    "pipi_get_followups_due",
    "pipi_search_opportunities",
    "pipi_update_status",
    "pipi_update_followup",
    "pipi_log_communication",
    "pipi_update_contact",
    "pipi_close_opportunity",
    "pipi_archive_opportunity",
    "pipi_mark_applied",
    "pipi_log_still_posted",
    "pipi_add_interview",
    "pipi_run_ob_import",
}

DASHBOARD_KEYS = {"total", "by_status", "analyzed", "avg_fit", "above_threshold", "follow_ups_due"}

# Runs server.py as __main__ after pointing config at a file that does not exist,
# so load_config() returns the defaults instead of reading the real config.
LAUNCHER = (
    "import runpy, sys; from pathlib import Path; "
    "sys.path.insert(0, sys.argv[1]); "
    "import config; config.CONFIG_PATH = Path(sys.argv[2]); "
    "runpy.run_path(sys.argv[3], run_name='__main__')"
)


async def _talk_to_server(db_path: Path, config_path: Path) -> tuple[set[str], dict]:
    env = dict(os.environ, PIPI_MCP_DB_PATH=str(db_path))
    params = StdioServerParameters(
        command=sys.executable,
        args=["-c", LAUNCHER, str(REPOSITORY_ROOT), str(config_path), str(SERVER)],
        env=env,
        cwd=str(REPOSITORY_ROOT),
    )
    async with stdio_client(params) as (read, write):
        async with ClientSession(read, write) as session:
            await session.initialize()
            listed = await session.list_tools()
            result = await session.call_tool("pipi_get_dashboard", {})
    texts = [block.text for block in result.content if getattr(block, "text", None)]
    assert len(texts) == 1, f"expected one text block, got {result.content!r}"
    return {tool.name for tool in listed.tools}, json.loads(texts[0])


def test_server_starts_over_stdio_and_lists_its_tools(tmp_path):
    db_path = tmp_path / "pipelinepilot.db"
    database.initialize_database(db_path)
    config_path = tmp_path / "no_such.config"

    names, dashboard = asyncio.run(
        asyncio.wait_for(_talk_to_server(db_path, config_path), timeout=60)
    )

    assert names == EXPECTED_TOOLS
    assert set(dashboard) == DASHBOARD_KEYS
    assert dashboard["total"] == 0
    assert not config_path.exists()
