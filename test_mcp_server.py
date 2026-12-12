"""ADR-019: the MCP server starts on the mcp 2.x SDK and serves its tools.

Executes the production server script (mcp_server/server.py) as __main__ in an
isolated subprocess and talks to it over stdio with the MCP SDK's own client.
Direct launch by Claude Desktop remains an operational acceptance test (ADR-019).

Isolation, enforced in the child before server.py runs (see LAUNCHER):
- config.CONFIG_PATH points at a file under tmp_path that does not exist, and
  any open() of the repository's real pipelinepilot.config raises.
- sqlite3.connect raises for every database except the disposable one, so a
  regression that ignores PIPI_MCP_DB_PATH fails before it opens any other file.
- The child gets only PIPI_MCP_DB_PATH and the guard settings; the SDK adds its
  own short list of safe variables (PATH, SYSTEMROOT, USERPROFILE and the like).
"""

import asyncio
import json
import sys
import time
from pathlib import Path

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

import database
from models import CONFIG_FILENAME

REPOSITORY_ROOT = Path(__file__).resolve().parent
SERVER = REPOSITORY_ROOT / "mcp_server" / "server.py"
REAL_CONFIG = REPOSITORY_ROOT / CONFIG_FILENAME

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

FIXTURE = {
    "folder_name": "ADR019Fixture_DirectorTestRole",
    "company_name": "ADR019 Fixture Company",
    "role_title": "Director Test Role",
    "status": "Applied",
}

# Installs the guards, then runs server.py as __main__.
# argv: 1 repository root, 2 replacement config path, 3 real config path,
#       4 the only database path sqlite3 may open, 5 server.py
LAUNCHER = """
import builtins, io, runpy, sqlite3, sys
from pathlib import Path
root, config_path, real_config, allowed_db, server = sys.argv[1:6]
real_config = Path(real_config).resolve()
allowed_db = Path(allowed_db).resolve()

def _is_real_config(file):
    try:
        return Path(file).resolve() == real_config
    except (TypeError, ValueError, OSError):
        return False

_open = builtins.open
def guarded_open(file, *args, **kwargs):
    if _is_real_config(file):
        raise PermissionError(f"test guard: real config {file} must not be opened")
    return _open(file, *args, **kwargs)
builtins.open = guarded_open
io.open = guarded_open

_connect = sqlite3.connect
def guarded_connect(database, *args, **kwargs):
    if Path(str(database)).resolve() != allowed_db:
        # sqlite3.DatabaseError, so the server reports it like any database failure
        raise sqlite3.DatabaseError(f"test guard: refused database {database}")
    return _connect(database, *args, **kwargs)
sqlite3.connect = guarded_connect

sys.path.insert(0, root)
import config
config.CONFIG_PATH = Path(config_path)
runpy.run_path(server, run_name="__main__")
"""


def _params(db_path: Path, allowed_db: Path, config_path: Path) -> StdioServerParameters:
    return StdioServerParameters(
        command=sys.executable,
        args=["-c", LAUNCHER, str(REPOSITORY_ROOT), str(config_path), str(REAL_CONFIG),
              str(allowed_db), str(SERVER)],
        env={"PIPI_MCP_DB_PATH": str(db_path)},
        cwd=str(REPOSITORY_ROOT),
    )


def _only_text(result) -> str:
    """The server's results are one JSON text block, with no error flag and no structured content."""
    assert result.is_error is False
    assert result.structured_content is None
    assert len(result.content) == 1, f"expected one content block, got {result.content!r}"
    assert result.content[0].type == "text"
    return result.content[0].text


async def _session_calls(params: StdioServerParameters, calls: list[tuple[str, dict]]):
    async with stdio_client(params) as (read, write):
        async with ClientSession(read, write) as session:
            await session.initialize()
            listed = await session.list_tools()
            results = [await session.call_tool(name, args) for name, args in calls]
    return listed, results


def _run(coroutine, timeout: float):
    return asyncio.run(asyncio.wait_for(coroutine, timeout=timeout))


def test_server_serves_its_tools_from_the_disposable_database(tmp_path):
    db_path = tmp_path / "pipelinepilot.db"
    database.initialize_database(db_path)
    database.create_opportunity(db_path, dict(FIXTURE))
    config_path = tmp_path / "no_such.config"

    listed, (dashboard_result, opportunity_result) = _run(
        _session_calls(_params(db_path, db_path, config_path), [
            ("pipi_get_dashboard", {}),
            ("pipi_get_opportunity", {"folder_name": FIXTURE["folder_name"]}),
        ]),
        timeout=60,
    )

    assert len(listed.tools) == len(EXPECTED_TOOLS)
    assert {tool.name for tool in listed.tools} == EXPECTED_TOOLS
    assert all(tool.output_schema is None for tool in listed.tools)

    dashboard = json.loads(_only_text(dashboard_result))
    assert set(dashboard) == DASHBOARD_KEYS
    assert dashboard["total"] == 1
    assert dashboard["by_status"] == {"Applied": 1}

    opportunity = json.loads(_only_text(opportunity_result))
    assert opportunity["folder_name"] == FIXTURE["folder_name"]
    assert opportunity["company_name"] == FIXTURE["company_name"]

    assert not config_path.exists()


def test_guard_refuses_any_database_but_the_disposable_one(tmp_path):
    """Exercises the isolation guard with synthetic paths only: the server is pointed
    at a database the guard does not allow, and the call must fail without opening it."""
    allowed_db = tmp_path / "allowed.db"
    forbidden_db = tmp_path / "forbidden.db"
    database.initialize_database(forbidden_db)
    config_path = tmp_path / "no_such.config"

    _, (dashboard_result,) = _run(
        _session_calls(_params(forbidden_db, allowed_db, config_path), [("pipi_get_dashboard", {})]),
        timeout=60,
    )

    text = " ".join(block.text for block in dashboard_result.content if getattr(block, "text", None))
    assert "test guard: refused database" in text
    assert "total" not in text
    assert not allowed_db.exists()


def test_unresponsive_server_is_stopped_after_a_timeout(tmp_path):
    """Checks the SDK's teardown on this platform (ADR-019 review, Gee G-3): a child that
    never answers is stopped once the caller's timeout cancels the session. The child
    writes a heartbeat file; after teardown the heartbeat must stop changing."""
    heartbeat = tmp_path / "heartbeat.txt"
    silent_child = (
        "import sys, time\n"
        "path = sys.argv[1]\n"
        "while True:\n"
        "    with open(path, 'w') as f:\n"
        "        f.write(str(time.monotonic()))\n"
        "    time.sleep(0.1)\n"
    )
    params = StdioServerParameters(command=sys.executable, args=["-c", silent_child, str(heartbeat)], env={})

    async def initialize_only():
        async with stdio_client(params) as (read, write):
            async with ClientSession(read, write) as session:
                await session.initialize()

    started = time.monotonic()
    try:
        _run(initialize_only(), timeout=3)
    except (asyncio.TimeoutError, TimeoutError):
        pass
    else:
        raise AssertionError("a server that never answers must not initialize")
    assert time.monotonic() - started < 15, "teardown after the timeout must be bounded"

    assert heartbeat.exists(), "the child never started"
    time.sleep(0.5)
    first = heartbeat.read_text()
    time.sleep(1.0)
    assert heartbeat.read_text() == first, "the child is still running after teardown"
