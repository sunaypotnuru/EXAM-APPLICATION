import pytest
import polyglot_sandbox as ps


@pytest.mark.asyncio
async def test_sandbox_network_lockdown_blocks_external_connections():
    """Verify that student Python code cannot make external network connections."""
    code = """
import socket

s = socket.socket()
try:
    s.connect(('8.8.8.8', 53))
    print('CONNECTED_FAIL')
except OSError as e:
    print('BLOCKED_SUCCESS:', type(e).__name__, str(e))
"""
    res = await ps.execute(
        slot_id="net-test-slot",
        roll="NETROLL01",
        files=[{"file_path": "main.py", "file_content": code}],
        entry_file="main.py",
        stdin_data="",
    )

    assert res["exit_code"] == 0
    stdout = res.get("stdout", "")
    assert "CONNECTED_FAIL" not in stdout
    assert "BLOCKED_SUCCESS" in stdout
    assert "Network is unreachable" in stdout


@pytest.mark.asyncio
async def test_sandbox_network_lockdown_blocks_external_dns_lookups():
    """Verify that student Python code cannot perform external DNS lookups."""
    code = """
import socket

try:
    socket.getaddrinfo('google.com', 80)
    print('DNS_FAIL')
except Exception as e:
    print('DNS_BLOCKED_SUCCESS:', type(e).__name__)
"""
    res = await ps.execute(
        slot_id="net-test-slot",
        roll="NETROLL02",
        files=[{"file_path": "main.py", "file_content": code}],
        entry_file="main.py",
        stdin_data="",
    )

    assert res["exit_code"] == 0
    stdout = res.get("stdout", "")
    assert "DNS_FAIL" not in stdout
    assert "DNS_BLOCKED_SUCCESS: gaierror" in stdout


@pytest.mark.asyncio
async def test_sandbox_allows_loopback_connection():
    """Verify that student Python code is permitted to connect to loopback services."""
    code = """
import socket

s = socket.socket()
try:
    # Attempt loopback connection on unused port - should get ConnectionRefusedError, NOT network unreachable!
    s.connect(('127.0.0.1', 65432))
except ConnectionRefusedError:
    print('LOOPBACK_ALLOWED_SUCCESS')
except OSError as e:
    print('UNEXPECTED_ERROR:', type(e).__name__, str(e))
"""
    res = await ps.execute(
        slot_id="net-test-slot",
        roll="NETROLL03",
        files=[{"file_path": "main.py", "file_content": code}],
        entry_file="main.py",
        stdin_data="",
    )

    assert res["exit_code"] == 0
    stdout = res.get("stdout", "")
    assert "LOOPBACK_ALLOWED_SUCCESS" in stdout
    assert "Network is unreachable" not in stdout


@pytest.mark.asyncio
async def test_sandbox_getaddrinfo_allowed_hosts_no_recursion():
    """Verify socket.getaddrinfo works cleanly on allowed hosts without RecursionError."""
    code = """
import socket

for h, p in (("127.0.0.1", 3306), ("localhost", 5432)):
    infos = socket.getaddrinfo(h, p, 0, socket.SOCK_STREAM)
    assert infos, f"No addrinfo for {h}"
print("GETADDRINFO_ALLOWED_OK")
"""
    res = await ps.execute(
        slot_id="net-test-slot",
        roll="NETROLL04",
        files=[{"file_path": "main.py", "file_content": code}],
        entry_file="main.py",
        stdin_data="",
    )

    assert res["exit_code"] == 0, res
    assert "GETADDRINFO_ALLOWED_OK" in res.get("stdout", "")
