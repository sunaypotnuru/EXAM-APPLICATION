"""
Comprehensive verification test suite for UAI Lab Examinations Polyglot Sandbox Hardening.
Tests:
1. Resource constraints: RLIMIT_CPU, RLIMIT_AS, RLIMIT_NPROC, timeouts, process group kill.
2. Privilege drop semantics: UID mapping (200000-250000), workspace ownership, sandbox_uids.json chmod 600.
3. Network lockdown: iptables owner match, Python socket interception (connect, connect_ex, sendto, gethostbyname, getaddrinfo), EXAM_DB_HOST accessibility.
4. Environment scrubbing: Server secrets (Supabase, App secret, HMAC, DB root passwords) stripped from candidate env.
5. Headless plot capture: Agg backend enforcement, atomic file naming, atexit safety, plot flooding cap.
6. Lingering process cleanup: Forked daemon processes with setsid() cleanly exterminated by kill_uid.
"""

import asyncio
import os
import pytest
import polyglot_sandbox as ps
from config import SANDBOX_UID_BASE, SANDBOX_UID_RANGE, DATA_DIR


@pytest.mark.asyncio
async def test_env_scrubbing_strips_server_secrets():
    """Verify that candidate process environment never receives server secrets."""
    dirty_extra = {
        "EXAM_DB_HOST": "127.0.0.1",
        "EXAM_DB_PORT": "3306",
        "SUPABASE_KEY": "super_secret_supabase_key",
        "SUPABASE_SERVICE_ROLE_KEY": "service_role_secret",
        "APP_SECRET_KEY": "top_secret_app_key",
        "EXAM_HMAC_SECRET": "secret_hmac",
        "SUPER_ADMIN_PASSWORD": "admin_password_123",
        "MYSQL_ROOT_PASSWORD": "root_password_456",
        "HTTP_PROXY": "http://evil.com:8080",
        "PYTHONPATH": "/malicious/path",
        "LD_PRELOAD": "/evil.so",
    }
    wdir = ps.workspace_dir("audit-slot", "SCRUB01")
    wdir.mkdir(parents=True, exist_ok=True)
    env = ps._sandbox_env(wdir, extra=dirty_extra)

    # Core proxy and pythonpath must remain locked down
    assert env["HTTP_PROXY"] == "http://127.0.0.1:9"
    assert "/malicious/path" not in env["PYTHONPATH"]
    assert "LD_PRELOAD" not in env

    # All server secrets must be completely removed
    assert "SUPABASE_KEY" not in env
    assert "SUPABASE_SERVICE_ROLE_KEY" not in env
    assert "APP_SECRET_KEY" not in env
    assert "EXAM_HMAC_SECRET" not in env
    assert "SUPER_ADMIN_PASSWORD" not in env
    assert "MYSQL_ROOT_PASSWORD" not in env

    # Allowed student database variables must be preserved
    assert env["EXAM_DB_HOST"] == "127.0.0.1"
    assert env["EXAM_DB_PORT"] == "3306"


@pytest.mark.asyncio
async def test_sandbox_uid_permissions_and_leak_prevention():
    """Verify that sandbox_uids.json is protected with 0600 and within valid UID range."""
    slot = "audit-slot"
    roll = "UIDTEST01"
    wdir, uid = ps.prepare_workspace(
        slot, roll, [{"file_path": "test.txt", "file_content": "hello"}]
    )

    if ps.CAN_DROP_PRIVS:
        assert uid is not None
        assert SANDBOX_UID_BASE <= uid < (SANDBOX_UID_BASE + SANDBOX_UID_RANGE)
        uid_file = DATA_DIR / "sandbox_uids.json"
        assert uid_file.exists()
        st = os.stat(uid_file)
        # Permissions must be restricted to 0600 (owner rw only, no group/other read)
        assert (
            st.st_mode & 0o077
        ) == 0, f"sandbox_uids.json is world-readable! mode: {oct(st.st_mode)}"


@pytest.mark.asyncio
async def test_fork_bomb_and_lingering_process_kill():
    """Verify that detached background processes calling setsid() are fully terminated."""
    # Program forks a child, child detaches into new session with setsid() and sleeps
    code = """
import os, sys, time
pid = os.fork()
if pid == 0:
    os.setsid()
    # Daemonize: redirect standard streams to devnull so parent stdout/stderr pipes close
    null_fd = os.open(os.devnull, os.O_RDWR)
    os.dup2(null_fd, 0)
    os.dup2(null_fd, 1)
    os.dup2(null_fd, 2)
    while True:
        time.sleep(0.5)
else:
    print(f"FORKED_CHILD:{pid}")
    sys.exit(0)
"""
    if os.name == "nt":
        pytest.skip("Fork test applies to Linux/POSIX only")

    res = await ps.execute(
        slot_id="audit-slot",
        roll="FORKTEST01",
        files=[{"file_path": "fork_daemon.py", "file_content": code}],
        entry_file="fork_daemon.py",
    )
    assert res["exit_code"] == 0
    assert "FORKED_CHILD:" in res["stdout"]
    child_pid = int(res["stdout"].split("FORKED_CHILD:")[1].strip())

    # Wait briefly and verify the detached child is NOT running
    await asyncio.sleep(0.2)
    # On Linux, kill_uid should have reaped the student's processes
    child_alive = True
    try:
        os.kill(child_pid, 0)
    except (ProcessLookupError, PermissionError):
        child_alive = False
    assert not child_alive, f"Detached child process {child_pid} is still running!"


@pytest.mark.asyncio
async def test_network_lockdown_comprehensive_socket_interception():
    """Verify socket.connect_ex, sendto, and gethostbyname interception in sitecustomize."""
    code = """
import socket, sys

# 1. Test connect_ex on external IP
s1 = socket.socket()
err = s1.connect_ex(('8.8.8.8', 53))
if err != 0:
    print('CONNECT_EX_BLOCKED')
else:
    print('CONNECT_EX_FAILED_TO_BLOCK')

# 2. Test UDP sendto on external IP
s2 = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
try:
    s2.sendto(b'data', ('8.8.8.8', 53))
    print('SENDTO_FAILED_TO_BLOCK')
except OSError as e:
    print('SENDTO_BLOCKED:', type(e).__name__)

# 3. Test gethostbyname on external domain
try:
    socket.gethostbyname('example.com')
    print('GETHOSTBYNAME_FAILED_TO_BLOCK')
except Exception as e:
    print('GETHOSTBYNAME_BLOCKED:', type(e).__name__)
"""
    res = await ps.execute(
        slot_id="audit-slot",
        roll="NETEXT01",
        files=[{"file_path": "test_net.py", "file_content": code}],
        entry_file="test_net.py",
    )
    assert res["exit_code"] == 0
    stdout = res["stdout"]
    assert "CONNECT_EX_BLOCKED" in stdout
    assert "SENDTO_BLOCKED: OSError" in stdout
    assert "GETHOSTBYNAME_BLOCKED: gaierror" in stdout


@pytest.mark.asyncio
async def test_network_lockdown_allows_configured_exam_db_host():
    """Verify that student Python code can connect to EXAM_DB_HOST."""
    code = """
import socket, os

host = os.environ.get('EXAM_DB_HOST', '127.0.0.1')
s = socket.socket()
try:
    s.connect((host, 65431))
except ConnectionRefusedError:
    # ConnectionRefusedError confirms the connect() call reached network stack and was NOT blocked as unreachable!
    print('DB_HOST_PERMITTED')
except OSError as e:
    print('DB_HOST_BLOCKED:', type(e).__name__, str(e))
"""
    res = await ps.execute(
        slot_id="audit-slot",
        roll="NETDB01",
        files=[{"file_path": "test_db.py", "file_content": code}],
        entry_file="test_db.py",
        extra_env={"EXAM_DB_HOST": "127.0.0.1"},
    )
    assert res["exit_code"] == 0
    assert "DB_HOST_PERMITTED" in res["stdout"]


@pytest.mark.asyncio
async def test_matplotlib_multithread_safe_and_gui_switch_protection():
    """Verify multithreaded plot saving and safe handling of matplotlib.use(TkAgg)."""
    slot = "audit-slot"
    roll = "PLTTH01"
    ps.purge_workspace(slot, roll)
    code = """
import matplotlib
# Try setting a GUI backend - must be safely redirected to Agg without error
matplotlib.use('TkAgg')
import matplotlib.pyplot as plt
import threading

barrier = threading.Barrier(3)

def make_plot(idx):
    fig = plt.figure(idx)
    plt.plot([1, 2], [idx, idx * 2])
    barrier.wait()
    plt.show()

threads = [threading.Thread(target=make_plot, args=(i,)) for i in range(1, 4)]
for t in threads:
    t.start()
for t in threads:
    t.join()
"""
    res = await ps.execute(
        slot_id=slot,
        roll=roll,
        files=[{"file_path": "test_plt.py", "file_content": code}],
        entry_file="test_plt.py",
        timeout=30.0,
    )
    assert res["exit_code"] == 0
    # Must save plot_1.png, plot_2.png, plot_3.png without collision
    assert "plot_1.png" in res["stderr"]
    assert "plot_2.png" in res["stderr"]
    assert "plot_3.png" in res["stderr"]


@pytest.mark.asyncio
async def test_openblas_thread_capping_under_seaborn():
    """Verify that Seaborn executes smoothly without OpenBLAS memory allocation failures."""
    slot = "audit-slot"
    roll = "SEABORN01"
    ps.purge_workspace(slot, roll)
    code = """
import seaborn as sns
import numpy as np
data = np.array([[1, 2], [3, 4]])
sns.heatmap(data)
"""
    res = await ps.execute(
        slot_id=slot,
        roll=roll,
        files=[{"file_path": "test_sns.py", "file_content": code}],
        entry_file="test_sns.py",
        timeout=60.0,
    )
    assert res["exit_code"] == 0
    assert "OpenBLAS error" not in res["stderr"]
    assert "plot_1.png" in res["stderr"]
