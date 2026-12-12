"""ADR-019: the MCP server starts on the mcp 2.x SDK and serves its tools.

Executes the production server script (mcp_server/server.py) as __main__ in an
isolated subprocess and talks to it over stdio with the MCP SDK's own client.
Direct launch by Claude Desktop remains an operational acceptance test (ADR-019).

Isolation, enforced in the child before server.py runs (see GUARDS and LAUNCHER):
- config.CONFIG_PATH points at a file under tmp_path that does not exist, and
  open(), io.open() and pathlib reads of the repository's real
  pipelinepilot.config raise.
- sqlite3.connect raises for every database except the disposable one, so a
  regression that ignores PIPI_MCP_DB_PATH fails before it opens any other file.
- The child gets only PIPI_MCP_DB_PATH; the SDK adds its own short list of safe
  variables (PATH, SYSTEMROOT, USERPROFILE and the like).
These are application-level guards for the audited access paths, not
operating-system isolation. test_guards_refuse_the_protected_config_and_other_databases
checks them with synthetic files.
"""

import asyncio
import json
import os
import signal
import sqlite3
import subprocess
import sys
import threading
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

# Test-only guards, installed in a child process before anything else runs.
# argv[1]: the protected config file; argv[2]: the only database sqlite3 may open.
# They are application-level guards for the audited access paths (Python's open,
# io.open, pathlib and sqlite3.connect), not operating-system isolation: os.open,
# hard links, native code and references captured before the patch are not covered.
GUARDS = """
import builtins, io, os, sqlite3, sys
from pathlib import Path
_protected = Path(sys.argv[1]).resolve()
_allowed_db = Path(sys.argv[2]).resolve()

def _resolve(file):
    return Path(os.fsdecode(file)).resolve()

_open = builtins.open
def guarded_open(file, *args, **kwargs):
    if not isinstance(file, int):  # an int is an already-open file descriptor
        try:
            target = _resolve(file)
        except (TypeError, ValueError, OSError) as exc:  # fail closed
            raise PermissionError(f"test guard: path not checkable {file!r}") from exc
        if target == _protected:
            raise PermissionError(f"test guard: real config {file!r} must not be opened")
    return _open(file, *args, **kwargs)
builtins.open = guarded_open
io.open = guarded_open

_connect = sqlite3.connect
def guarded_connect(database, *args, **kwargs):
    # sqlite3.DatabaseError, so the server reports it like any database failure
    try:
        resolved = _resolve(database)
    except (TypeError, ValueError, OSError) as exc:
        raise sqlite3.DatabaseError("test guard: invalid database path") from exc
    if resolved != _allowed_db:
        raise sqlite3.DatabaseError(f"test guard: refused database {database!r}")
    return _connect(str(resolved), *args, **kwargs)  # open exactly what was checked
sqlite3.connect = guarded_connect
"""

# Guards, then server.py as __main__.
# argv: 1 real config, 2 allowed database, 3 repository root, 4 replacement config path, 5 server.py
LAUNCHER = GUARDS + """
import runpy
root, config_path, server = sys.argv[3:6]
sys.path.insert(0, root)
import config
config.CONFIG_PATH = Path(config_path)
runpy.run_path(server, run_name="__main__")
"""


def _params(db_path: Path, allowed_db: Path, config_path: Path) -> StdioServerParameters:
    return StdioServerParameters(
        command=sys.executable,
        args=["-c", LAUNCHER, str(REAL_CONFIG), str(allowed_db), str(REPOSITORY_ROOT),
              str(config_path), str(SERVER)],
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


def _process_alive(pid: int) -> bool:
    if sys.platform == "win32":
        import ctypes
        kernel32 = ctypes.windll.kernel32
        handle = kernel32.OpenProcess(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
        if not handle:
            return False
        try:
            code = ctypes.c_ulong()
            kernel32.GetExitCodeProcess(handle, ctypes.byref(code))
            return code.value == 259  # STILL_ACTIVE
        finally:
            kernel32.CloseHandle(handle)
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def _kill(pid: int) -> None:
    """Best-effort cleanup if a child survives the SDK teardown."""
    try:
        if sys.platform == "win32":
            import ctypes
            handle = ctypes.windll.kernel32.OpenProcess(0x0001, False, pid)  # PROCESS_TERMINATE
            if handle:
                ctypes.windll.kernel32.TerminateProcess(handle, 1)
                ctypes.windll.kernel32.CloseHandle(handle)
        else:
            os.kill(pid, signal.SIGKILL)
    except OSError:
        pass


def test_unresponsive_server_is_stopped_after_a_timeout(tmp_path):
    """Checks the SDK's teardown on this platform (ADR-019 review, Gee G-3, CR-3): a child
    that never answers is stopped once the caller's timeout cancels the session. The child
    writes its PID and a heartbeat; after teardown the PID must no longer be a live process.
    The elapsed-time check measures a teardown that completed; it is not a hard deadline
    (a teardown that never returned would hang this test)."""
    heartbeat = tmp_path / "heartbeat.txt"
    silent_child = (
        "import os, sys, time\n"
        "path = sys.argv[1]\n"
        "while True:\n"
        "    with open(path, 'w') as f:\n"
        "        f.write(f'{os.getpid()} {time.monotonic()}')\n"
        "    time.sleep(0.1)\n"
    )
    params = StdioServerParameters(command=sys.executable, args=["-c", silent_child, str(heartbeat)], env={})

    async def initialize_only():
        async with stdio_client(params) as (read, write):
            async with ClientSession(read, write) as session:
                await session.initialize()

    started = time.monotonic()
    try:
        _run(initialize_only(), timeout=10)
    except (asyncio.TimeoutError, TimeoutError):
        pass
    else:
        raise AssertionError("a server that never answers must not initialize")
    assert time.monotonic() - started < 25, "teardown after the timeout took too long"

    assert heartbeat.exists(), "the child never started"
    pid = None
    for _ in range(20):  # a read can land between truncate and write
        parts = heartbeat.read_text().split()
        if len(parts) == 2:
            pid = int(parts[0])
            break
        time.sleep(0.05)
    assert pid is not None, "the child never wrote a valid heartbeat"

    time.sleep(0.5)
    alive = _process_alive(pid)
    if alive:
        _kill(pid)
    assert not alive, f"child process {pid} is still running after teardown"


PROBE = """
import json
protected, other_file, forbidden_db = sys.argv[3:6]
results = {}
def attempt(name, action):
    try:
        action()
        results[name] = "allowed"
    except (PermissionError, sqlite3.DatabaseError):
        results[name] = "refused"
attempt("open_str", lambda: open(protected).read())
attempt("open_bytes", lambda: open(os.fsencode(protected)).read())
attempt("io_open", lambda: io.open(protected).read())
attempt("path_read_text", lambda: Path(protected).read_text())
attempt("open_other_file", lambda: open(other_file).read())
attempt("connect_forbidden", lambda: sqlite3.connect(forbidden_db).close())
attempt("connect_forbidden_bytes", lambda: sqlite3.connect(os.fsencode(forbidden_db)).close())
attempt("connect_allowed", lambda: sqlite3.connect(sys.argv[2]).close())
print(json.dumps(results))
"""


def test_guards_refuse_the_protected_config_and_other_databases(tmp_path):
    """Negative control for the guards (Gee CR-1, CR-2), with synthetic files only."""
    protected = tmp_path / "protected.config"
    protected.write_text("{}")
    other_file = tmp_path / "other.txt"
    other_file.write_text("ok")
    allowed_db = tmp_path / "allowed.db"
    forbidden_db = tmp_path / "forbidden.db"

    completed = subprocess.run(
        [sys.executable, "-c", GUARDS + PROBE, str(protected), str(allowed_db), str(protected),
         str(other_file), str(forbidden_db)],
        capture_output=True, text=True, timeout=60, cwd=str(tmp_path),
    )
    assert completed.returncode == 0, completed.stderr
    results = json.loads(completed.stdout)
    assert results == {
        "open_str": "refused",
        "open_bytes": "refused",
        "io_open": "refused",
        "path_read_text": "refused",
        "open_other_file": "allowed",
        "connect_forbidden": "refused",
        "connect_forbidden_bytes": "refused",
        "connect_allowed": "allowed",
    }
    assert not forbidden_db.exists()


def test_overlapping_ob_imports_do_not_overlap_or_leave_connect_patched(tmp_path, monkeypatch):
    """mcp 2.x can run tools concurrently (ADR-019, Gee's L-3 objection). Two imports started
    together must run one at a time and leave sqlite3.connect as it was."""
    import ob_bridge
    import vault
    from mcp_server.tools import PipelinePilotTools

    db_path = tmp_path / "pipelinepilot.db"
    database.initialize_database(db_path)
    monkeypatch.setattr(vault, "get_secret", lambda item, caller: "synthetic-key")

    state = {"running": 0, "most": 0}
    state_lock = threading.Lock()
    both_started = threading.Barrier(2)

    def slow_import(db, url, key):
        with state_lock:
            state["running"] += 1
            state["most"] = max(state["most"], state["running"])
        time.sleep(0.3)
        with state_lock:
            state["running"] -= 1
        return {"fetched": 0}

    monkeypatch.setattr(ob_bridge, "run_import", slow_import)
    tools = PipelinePilotTools(db_path, {"ob_supabase_url": "https://example.invalid"},
                               "PIPI_MCP_DB_PATH override")
    original = sqlite3.connect
    results = []

    def call():
        both_started.wait(timeout=10)
        results.append(tools.run_ob_import())

    threads = [threading.Thread(target=call) for _ in range(2)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=30)

    assert results == [{"fetched": 0}, {"fetched": 0}]
    assert state["most"] == 1, "two imports ran at the same time"
    assert sqlite3.connect is original, "an import left sqlite3.connect patched"
