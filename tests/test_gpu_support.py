"""
Tests for GPU configuration, sandbox GPU scheduling/rlimits/env isolation,
non-intrusive nvidia-smi telemetry, and Docker GPU compose/setup integrity.
"""

import os
import subprocess
import sys
from pathlib import Path
from unittest import mock

import pytest

ROOT = Path(__file__).resolve().parent.parent
BACKEND_DIR = ROOT / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))


def test_gpu_config_rtx4060_vram_clamping():
    import gpu_config as gc

    # RTX 4060 has ~8188 MB VRAM; 3 concurrent jobs -> 85% * 8188 / 3 = ~2319 MB -> capped at requested 2048 MB
    assert gc.effective_gpu_memory_limit_mb(8188, 2048, 3) == 2048
    # If faculty configured 4096 MB/job with 4 concurrent jobs on 8188 MB VRAM -> clamped safely to ~1739 MB
    clamped = gc.effective_gpu_memory_limit_mb(8188, 4096, 4)
    assert clamped == int((8188 * 0.85) // 4)
    assert clamped * 4 < 8188

    frac = gc.effective_gpu_memory_fraction(8188, 2048, 3)
    assert 0.08 <= frac <= 0.30


def test_gpu_ml_framework_detection_and_sandbox_env(tmp_path, monkeypatch):
    import polyglot_sandbox as ps

    wdir_plain = tmp_path / "plain"
    wdir_plain.mkdir()
    (wdir_plain / "main.py").write_text("print(2 + 2)\n", encoding="utf-8")
    assert ps._uses_gpu_ml_frameworks("python", wdir_plain) is False

    wdir_ml = tmp_path / "ml"
    wdir_ml.mkdir()
    (wdir_ml / "train.py").write_text("import torch\nprint(torch.__name__)\n", encoding="utf-8")
    assert ps._uses_gpu_ml_frameworks("python", wdir_ml) is True
    assert ps._uses_gpu_ml_frameworks("c", wdir_ml) is False

    monkeypatch.setattr(ps, "HAS_GPU", False)
    env_cpu = ps._sandbox_env(wdir_ml, extra={"UAI_GPU_MEMORY_LIMIT_MB": "99999", "APP_SECRET_KEY": "nope"})
    assert env_cpu["CUDA_VISIBLE_DEVICES"] == ""
    assert "UAI_GPU_MEMORY_LIMIT_MB" not in env_cpu
    assert "APP_SECRET_KEY" not in env_cpu

    monkeypatch.setattr(ps, "HAS_GPU", True)
    env_gpu = ps._sandbox_env(
        wdir_ml,
        extra={"UAI_GPU_MEMORY_LIMIT_MB": "99999", "LD_LIBRARY_PATH": "/evil", "SUPABASE_KEY": "bad"},
        gpu_mode=True,
    )
    assert env_gpu["CUDA_MODULE_LOADING"] == "LAZY"
    assert env_gpu["TF_FORCE_GPU_ALLOW_GROWTH"] == "true"
    assert env_gpu["PYTORCH_CUDA_ALLOC_CONF"] == ("expandable_segments:True" if ps.IS_POSIX else "max_split_size_mb:128")
    assert env_gpu["UAI_GPU_MEMORY_LIMIT_MB"] != "99999"
    assert env_gpu.get("LD_LIBRARY_PATH") != "/evil"
    assert "SUPABASE_KEY" not in env_gpu


def test_compute_rlimit_as_bytes_scales_for_gpu_mode():
    import polyglot_sandbox as ps

    cpu_cap = ps._compute_rlimit_as_bytes(gpu_mode=False)
    gpu_cap = ps._compute_rlimit_as_bytes(gpu_mode=True)
    assert gpu_cap >= 32768 * 1024 * 1024
    assert gpu_cap > cpu_cap


def test_detect_gpu_prefers_nvidia_smi_before_torch():
    import main as m

    fake_out = subprocess.CompletedProcess(
        args=["nvidia-smi"],
        returncode=0,
        stdout="NVIDIA GeForce RTX 4060 Laptop GPU, 8188, 512, 575.51, 14\n",
        stderr="",
    )
    with mock.patch("main.shutil.which", return_value="/usr/bin/nvidia-smi"), \
         mock.patch("main.subprocess.run", return_value=fake_out):
        info = m._detect_gpu()

    assert info["available"] is True
    assert "RTX 4060" in info["name"]
    assert info["memory_total_mb"] == 8188
    assert info["memory_used_mb"] == 512
    assert info["driver_version"] == "575.51"
    assert info["utilization_percent"] == 14
    assert "gpu_config" in info


def test_docker_gpu_files_and_entrypoint_configured():
    entrypoint_path = ROOT / "docker-entrypoint.sh"
    if not entrypoint_path.is_file():
        entrypoint_path = Path("/usr/local/bin/docker-entrypoint.sh")
    entrypoint = entrypoint_path.read_text(encoding="utf-8")

    assert "01-nvidia-runtime.conf" in entrypoint

    # docker-compose.gpu.yml and Dockerfile live at repo root (not copied into runtime image /app)
    gpu_yml_path = ROOT / "docker-compose.gpu.yml"
    if gpu_yml_path.is_file():
        gpu_yml = gpu_yml_path.read_text(encoding="utf-8")
        assert 'shm_size: "2gb"' in gpu_yml
        assert "GPU_MEMORY_LIMIT_MB" in gpu_yml
        assert "MAX_CONCURRENT_GPU_JOBS" in gpu_yml
        assert "CUDA_MODULE_LOADING" in gpu_yml
        assert "PYTORCH_CUDA_ALLOC_CONF" in gpu_yml

    dockerfile_path = ROOT / "Dockerfile"
    if dockerfile_path.is_file():
        dockerfile = dockerfile_path.read_text(encoding="utf-8")
        assert "00-nvidia-pip.conf" in dockerfile
        assert "ldconfig" in dockerfile
    else:
        assert Path("/etc/ld.so.conf.d/00-nvidia-pip.conf").is_file()


def test_live_gpu_pytorch_and_tensorflow_when_hardware_present():
    """On a GPU-enabled host/container, verify PyTorch and TensorFlow both see CUDA."""
    import gpu_config as gc

    if not gc.HAS_GPU:
        pytest.skip("CPU-only host (GPU_ENABLED!=true or no NVIDIA GPU attached)")

    import torch
    assert torch.cuda.is_available(), "HAS_GPU=True but torch.cuda.is_available() returned False"
    assert torch.cuda.device_count() >= 1

    if sys.platform != "win32":
        # Official TensorFlow >= 2.11 dropped native Windows GPU support (runs in Linux/WSL2/Docker).
        try:
            import tensorflow as tf
            gpus = tf.config.list_physical_devices("GPU")
            assert len(gpus) >= 1, "HAS_GPU=True but TensorFlow sees zero GPU devices"
        except ImportError:
            pass


def test_sitecustomize_lazy_torch_and_tf_vram_hooks(tmp_path):
    """Verify sandbox_hooks/sitecustomize.py applies PyTorch fraction & TF logical VRAM cap without eager CUDA init."""
    fake_pkg_dir = tmp_path / "fake_ml"
    (fake_pkg_dir / "torch").mkdir(parents=True)
    (fake_pkg_dir / "tensorflow").mkdir(parents=True)

    (fake_pkg_dir / "torch" / "__init__.py").write_text("from . import cuda\n", encoding="utf-8")
    (fake_pkg_dir / "torch" / "cuda.py").write_text(
        "calls = []\n"
        "def _lazy_init():\n"
        "    calls.append('lazy_init')\n"
        "def set_per_process_memory_fraction(frac):\n"
        "    calls.append(('fraction', frac))\n",
        encoding="utf-8",
    )
    (fake_pkg_dir / "tensorflow" / "__init__.py").write_text(
        "calls = []\n"
        "class config:\n"
        "    class LogicalDeviceConfiguration:\n"
        "        def __init__(self, memory_limit=None):\n"
        "            self.memory_limit = memory_limit\n"
        "    @staticmethod\n"
        "    def list_physical_devices(kind):\n"
        "        return ['GPU:0'] if kind == 'GPU' else []\n"
        "    @staticmethod\n"
        "    def set_logical_device_configuration(dev, cfgs):\n"
        "        calls.append(('tf_limit', dev, cfgs[0].memory_limit))\n"
        "    class experimental:\n"
        "        @staticmethod\n"
        "        def set_memory_growth(dev, val):\n"
        "            raise AssertionError('Should not call set_memory_growth when set_logical_device_configuration succeeded')\n",
        encoding="utf-8",
    )

    runner = tmp_path / "check_hooks.py"
    runner.write_text(
        "import sys\n"
        f"sys.path.insert(0, {repr(str(fake_pkg_dir))})\n"
        "import torch\n"
        "assert torch.cuda.calls == [], f'Eager init happened: {torch.cuda.calls}'\n"
        "torch.cuda._lazy_init()\n"
        "assert torch.cuda.calls == ['lazy_init', ('fraction', 0.25)], torch.cuda.calls\n"
        "import tensorflow as tf\n"
        "assert tf.calls == [('tf_limit', 'GPU:0', 2048)], tf.calls\n"
        "print('HOOKS_OK')\n",
        encoding="utf-8",
    )

    hooks_dir = str(BACKEND_DIR / "sandbox_hooks")
    env = dict(os.environ)
    env["PYTHONPATH"] = hooks_dir
    env["UAI_GPU_MEMORY_FRACTION"] = "0.25"
    env["UAI_GPU_MEMORY_LIMIT_MB"] = "2048"
    res = subprocess.run([sys.executable, str(runner)], env=env, capture_output=True, text=True, timeout=45)
    assert res.returncode == 0, res.stderr + res.stdout
    assert "HOOKS_OK" in res.stdout


@pytest.mark.asyncio
async def test_gpu_semaphore_bounds_gpu_jobs_without_starving_cpu_runs(monkeypatch):
    """Even if 8 GPU jobs burst simultaneously, at most MAX_CONCURRENT_GPU_JOBS enter GPU/sandbox at once while CPU runs proceed immediately."""
    import asyncio
    import polyglot_sandbox as ps

    monkeypatch.setattr(ps, "HAS_GPU", True)
    monkeypatch.setattr(ps, "MAX_CONCURRENT_GPU_JOBS", 2)
    ps._gpu_semaphore = None
    ps._gpu_sem_loop = None

    active_gpu = 0
    peak_gpu = 0
    cpu_finished_while_gpu_busy = False
    two_gpus_active = asyncio.Event()
    release_gpus = asyncio.Event()

    async def fake_run_capture(cmd, cwd, env, stdin_data, timeout, uid, cpu_seconds, limit_memory, **kwargs):
        nonlocal active_gpu, peak_gpu, cpu_finished_while_gpu_busy
        is_gpu = bool(kwargs.get("gpu_mode"))
        if is_gpu:
            active_gpu += 1
            peak_gpu = max(peak_gpu, active_gpu)
            if active_gpu >= 2:
                two_gpus_active.set()
            await asyncio.wait_for(release_gpus.wait(), timeout=5.0)
            active_gpu -= 1
        else:
            if active_gpu > 0:
                cpu_finished_while_gpu_busy = True
            await asyncio.sleep(0.01)
        return {"stdout": "ok\n", "stderr": "", "exit_code": 0, "duration": 0.01, "timed_out": False, "truncated": False}

    monkeypatch.setattr(ps, "_run_capture", fake_run_capture)

    gpu_files = [{"file_path": "train.py", "file_content": "import torch\nprint('hi')\n"}]
    cpu_files = [{"file_path": "plain.py", "file_content": "print('hi')\n"}]

    gpu_tasks = [
        asyncio.create_task(ps.execute("slot-gpu", f"GPU{i}", gpu_files, "train.py"))
        for i in range(6)
    ]
    await asyncio.wait_for(two_gpus_active.wait(), timeout=10.0)
    # Saturating GPU semaphore must never starve CPU executions
    cpu_results = await asyncio.gather(
        *[ps.execute("slot-gpu", f"CPU{i}", cpu_files, "plain.py") for i in range(4)]
    )
    release_gpus.set()
    gpu_results = await asyncio.gather(*gpu_tasks)
    results = list(gpu_results) + list(cpu_results)
    assert all(r["success"] for r in results)
    assert peak_gpu == 2, f"Expected peak GPU concurrency 2, got {peak_gpu}"
    assert cpu_finished_while_gpu_busy is True


def test_detect_gpu_never_imports_torch_or_falsely_activates_wmi(monkeypatch):
    """_detect_gpu() must not allocate a CUDA context inside the FastAPI server or mark DirectX WMI active when GPU_ENABLED=false."""
    import gpu_config as gc
    import main as m

    monkeypatch.setattr(gc, "GPU_ENABLED", False)
    fake_wmi = subprocess.CompletedProcess(
        args=["powershell"],
        returncode=0,
        stdout="NVIDIA GeForce RTX 4060 Laptop GPU\nIntel(R) UHD Graphics\n",
        stderr="",
    )
    with mock.patch("main.shutil.which", return_value=None), \
         mock.patch("main.os.name", "nt"), \
         mock.patch("main.subprocess.run", return_value=fake_wmi):
        info = m._detect_gpu()

    assert info["available"] is False
    assert info.get("hardware_detected") is True
    assert info.get("sandbox_active") is False
    assert "RTX 4060" in info["name"]


def test_gpu_import_detection_precision_and_rlimit_scaling(tmp_path):
    import polyglot_sandbox as ps

    # Bare word 'cuda' inside a comment/print must NOT falsely mark CPU script as GPU workload
    comment_dir = tmp_path / "comment_only"
    comment_dir.mkdir()
    (comment_dir / "main.py").write_text("# discuss cuda architecture in notes\nprint('cuda ok')\n", encoding="utf-8")
    assert ps._uses_gpu_ml_frameworks("python", comment_dir) is False

    # Newly covered ML/DL packages must trigger GPU framework detection
    cv_dir = tmp_path / "cv_proj"
    cv_dir.mkdir()
    (cv_dir / "main.py").write_text("import torchvision\nprint(1)\n", encoding="utf-8")
    assert ps._uses_gpu_ml_frameworks("python", cv_dir) is True

    assert ps._compute_rlimit_as_bytes(gpu_mode=True) >= 65536 * 1024 * 1024


