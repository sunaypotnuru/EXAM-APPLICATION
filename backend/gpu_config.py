"""
GPU Configuration and Management for Student ML Training
Handles GPU detection, memory limits, and concurrent job scheduling
"""

import logging
import math
import os
import shutil
import subprocess
from typing import Any, Dict

logger = logging.getLogger(__name__)


def env_bool(name: str, default: bool) -> bool:
    val = os.environ.get(name)
    if val is None:
        return default
    return val.strip().lower() in ("1", "true", "yes", "on")


def env_int(name: str, default: int) -> int:
    try:
        val = float(os.environ.get(name, default))
        if not math.isfinite(val):
            return default
        return int(val)
    except (TypeError, ValueError, OverflowError):
        return default


# GPU Configuration
GPU_ENABLED = env_bool("GPU_ENABLED", False)
GPU_MEMORY_LIMIT_MB = max(256, env_int("GPU_MEMORY_LIMIT_MB", 2048))
MAX_CONCURRENT_GPU_JOBS = max(1, env_int("MAX_CONCURRENT_GPU_JOBS", 3))

GPU_NAME = ""
GPU_TOTAL_VRAM_MB = 0
GPU_DRIVER_VERSION = ""


def _probe_nvidia_smi() -> Dict[str, Any]:
    """Query GPU properties via nvidia-smi without initializing CUDA in this process."""
    nvidia_smi = shutil.which("nvidia-smi")
    if not nvidia_smi:
        return {}
    try:
        res = subprocess.run(
            [
                nvidia_smi,
                "--query-gpu=name,memory.total,driver_version",
                "--format=csv,noheader,nounits",
            ],
            capture_output=True,
            text=True,
            timeout=5,
        )
        if res.returncode == 0 and res.stdout.strip():
            first_line = res.stdout.strip().splitlines()[0].strip()
            parts = [p.strip() for p in first_line.split(",")]
            if parts and parts[0]:
                vram = 0
                if len(parts) > 1:
                    try:
                        vram = int(float(parts[1]))
                    except (TypeError, ValueError):
                        vram = 0
                drv = parts[2] if len(parts) > 2 else ""
                return {
                    "name": parts[0],
                    "memory_total_mb": max(0, vram),
                    "driver_version": drv,
                }
    except Exception as e:
        logger.debug(f"nvidia-smi GPU detection failed: {e}")
    return {}


def detect_gpu() -> bool:
    """Detect if GPU is available without initializing CUDA in the API server process."""
    global GPU_NAME, GPU_TOTAL_VRAM_MB, GPU_DRIVER_VERSION
    if not GPU_ENABLED:
        GPU_NAME = ""
        GPU_TOTAL_VRAM_MB = 0
        GPU_DRIVER_VERSION = ""
        return False

    info = _probe_nvidia_smi()
    if info:
        GPU_NAME = info["name"]
        GPU_TOTAL_VRAM_MB = info["memory_total_mb"]
        GPU_DRIVER_VERSION = info["driver_version"]
        logger.info(
            f"NVIDIA GPU detected via nvidia-smi: {GPU_NAME} "
            f"({GPU_TOTAL_VRAM_MB} MB VRAM, driver {GPU_DRIVER_VERSION or 'unknown'})"
        )
        return True

    # Fallback: `nvidia-smi -L` in case `--query-gpu` is unsupported
    nvidia_smi = shutil.which("nvidia-smi")
    if nvidia_smi:
        try:
            res = subprocess.run(
                [nvidia_smi, "-L"],
                capture_output=True,
                text=True,
                timeout=5,
            )
            if res.returncode == 0 and "GPU " in (res.stdout or ""):
                GPU_NAME = res.stdout.strip().splitlines()[0].strip()
                GPU_TOTAL_VRAM_MB = 0
                logger.info(f"NVIDIA GPU detected via nvidia-smi: {GPU_NAME}")
                return True
        except Exception as e:
            logger.debug(f"nvidia-smi -L GPU detection failed: {e}")

    return False


def effective_gpu_memory_limit_mb(
    total_vram_mb: int = -1,
    requested_limit_mb: int = -1,
    max_concurrent: int = -1,
) -> int:
    """Return a per-job VRAM cap in MB that prevents OOM across concurrent jobs.

    Leaves ~15% VRAM headroom for CUDA driver contexts and display/compositor
    processes (critical on 8 GB workstation GPUs such as the RTX 4060).
    """
    req = GPU_MEMORY_LIMIT_MB if requested_limit_mb <= 0 else int(requested_limit_mb)
    jobs = MAX_CONCURRENT_GPU_JOBS if max_concurrent <= 0 else max(1, int(max_concurrent))
    total = GPU_TOTAL_VRAM_MB if total_vram_mb < 0 else int(total_vram_mb)
    if total > 0:
        safe_budget_per_job = max(512, int((total * 0.85) // jobs))
        return min(req, safe_budget_per_job)
    return req


def effective_gpu_memory_fraction(
    total_vram_mb: int = -1,
    requested_limit_mb: int = -1,
    max_concurrent: int = -1,
) -> float:
    """Compute a PyTorch-compatible per-process CUDA memory fraction (0.08..0.95)."""
    total = GPU_TOTAL_VRAM_MB if total_vram_mb < 0 else int(total_vram_mb)
    eff_mb = effective_gpu_memory_limit_mb(total, requested_limit_mb, max_concurrent)
    if total <= 0:
        return 0.5
    frac = eff_mb / float(total)
    return round(min(0.95, max(0.08, frac)), 3)


def get_gpu_runtime_summary() -> Dict[str, Any]:
    """Return structured GPU policy & hardware metrics without touching CUDA."""
    return {
        "enabled": bool(GPU_ENABLED),
        "active": bool(HAS_GPU),
        "name": GPU_NAME or ("CPU mode" if not HAS_GPU else "NVIDIA GPU"),
        "total_vram_mb": int(GPU_TOTAL_VRAM_MB),
        "driver_version": GPU_DRIVER_VERSION or "N/A",
        "configured_memory_limit_mb": int(GPU_MEMORY_LIMIT_MB),
        "effective_per_job_mb": int(effective_gpu_memory_limit_mb()),
        "effective_memory_fraction": float(effective_gpu_memory_fraction()),
        "max_concurrent_jobs": int(MAX_CONCURRENT_GPU_JOBS),
    }


# Detect on module load
HAS_GPU = detect_gpu()

if HAS_GPU:
    logger.info(
        f"GPU acceleration enabled for student ML training "
        f"(effective cap: {effective_gpu_memory_limit_mb()} MB/job, max concurrent: {MAX_CONCURRENT_GPU_JOBS})"
    )
else:
    logger.info("Running in CPU-only mode (GPU not detected or disabled)")
