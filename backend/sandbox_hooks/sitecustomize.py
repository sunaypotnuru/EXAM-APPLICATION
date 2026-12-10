"""
Automatic visualization capture and network lockdown hook for ExamProctor Python Sandbox.
Enforces defense-in-depth network isolation to block external socket connections and DNS lookups.
Enables headless automatic figure saving for Matplotlib, Seaborn, and Pandas plotting.

When student code executes:
- Any attempts to reach external internet or unapproved hostnames fail immediately.
- Supported internal databases (EXAM_DB_HOST, MySQL, Postgres, loopback) remain accessible.
- Calling `plt.show()` captures all open figures and saves them as `plot_1.png`, `plot_2.png`, etc.
- If the script finishes without calling `plt.show()`, an `atexit` hook automatically saves any active figures.
- File naming is race-condition safe across multiple threads and child processes.
- Memory leaks from unclosed figures are prevented.
- Notifies student via stderr: `[Plot saved to workspace: plot_1.png]`.
"""

import atexit
import builtins
import os
import socket
import sys
import threading

# =============================================================================
# 1. NETWORK ISOLATION (Defense-in-depth against outbound socket / DNS leakage)
# =============================================================================
def _build_network_guard():
    import _socket as _raw_socket_mod

    _orig_connect = socket.socket.connect
    _orig_connect_ex = socket.socket.connect_ex
    _orig_sendto = socket.socket.sendto
    _orig_sendmsg = getattr(socket.socket, "sendmsg", None)
    _orig_getaddrinfo = socket.getaddrinfo
    _orig_c_getaddrinfo = getattr(_raw_socket_mod, "getaddrinfo", None)
    _orig_gethostbyname = _raw_socket_mod.gethostbyname
    _orig_gethostbyname_ex = _raw_socket_mod.gethostbyname_ex
    _orig_gethostbyaddr = _raw_socket_mod.gethostbyaddr
    _orig_getnameinfo = _raw_socket_mod.getnameinfo

    _ALLOWED_HOSTS = {
        "127.0.0.1",
        "::1",
        "localhost",
    }

    for _env_key in ("EXAM_DB_HOST", "MYSQL_HOST", "POSTGRES_HOST"):
        _val = os.environ.get(_env_key, "").strip().lower()
        if _val:
            _ALLOWED_HOSTS.add(_val)
            if not all(c in "0123456789abcdefABCDEF:." for c in _val):
                try:
                    for _info in _orig_getaddrinfo(_val, None):
                        if isinstance(_info[4], tuple) and _info[4]:
                            _ALLOWED_HOSTS.add(str(_info[4][0]).strip().lower())
                except Exception:
                    pass
    _ALLOWED_HOSTS.add("exam-mysql")
    _ALLOWED_HOSTS.add("exam-postgres")

    try:
        _BLOCKED_SERVER_PORT = int(os.environ.get("EXAM_SERVER_PORT", "8000") or "8000")
    except (TypeError, ValueError):
        _BLOCKED_SERVER_PORT = 8000

    def _is_unix_socket(sock_obj) -> bool:
        af_unix = getattr(socket, "AF_UNIX", None)
        return af_unix is not None and getattr(sock_obj, "family", None) == af_unix

    def _is_loopback_host(h: str) -> bool:
        return h in ("127.0.0.1", "::1", "localhost") or h.startswith("127.")

    def _is_allowed(host, port=None) -> bool:
        if isinstance(host, (bytes, bytearray)):
            host = host.decode("ascii", "ignore")
        if not host or not isinstance(host, str):
            return False
        h = host.strip().lower()
        if port is not None and _BLOCKED_SERVER_PORT > 0:
            try:
                if int(port) == _BLOCKED_SERVER_PORT and _is_loopback_host(h):
                    return False
            except (TypeError, ValueError):
                pass
        return h in _ALLOWED_HOSTS or h.startswith("127.")

    def _extract_host_port(address):
        try:
            if isinstance(address, (tuple, list)) and len(address) > 0:
                host = address[0]
                port = address[1] if len(address) > 1 else None
                return host, port
            return address, None
        except Exception:
            return None, None

    def _sandboxed_connect(self, address):
        if _is_unix_socket(self):
            return _orig_connect(self, address)
        host, port = _extract_host_port(address)
        if _is_allowed(host, port):
            return _orig_connect(self, address)
        raise OSError(
            101,
            "Network is unreachable: external network access is strictly prohibited during examinations.",
        )

    def _sandboxed_connect_ex(self, address):
        if _is_unix_socket(self):
            return _orig_connect_ex(self, address)
        host, port = _extract_host_port(address)
        if _is_allowed(host, port):
            return _orig_connect_ex(self, address)
        return 101  # ENETUNREACH

    def _sandboxed_sendto(self, *args, **kwargs):
        address = None
        if len(args) >= 2:
            address = args[-1]
        elif "address" in kwargs:
            address = kwargs["address"]
        if address is not None and not _is_unix_socket(self):
            host, port = _extract_host_port(address)
            if not _is_allowed(host, port):
                raise OSError(
                    101,
                    "Network is unreachable: external network access is strictly prohibited during examinations.",
                )
        return _orig_sendto(self, *args, **kwargs)

    def _sandboxed_sendmsg(self, *args, **kwargs):
        address = None
        if len(args) >= 4:
            address = args[3]
        elif "address" in kwargs:
            address = kwargs["address"]
        if address is not None and not _is_unix_socket(self):
            host, port = _extract_host_port(address)
            if not _is_allowed(host, port):
                raise OSError(
                    101,
                    "Network is unreachable: external network access is strictly prohibited during examinations.",
                )
        return _orig_sendmsg(self, *args, **kwargs)

    def _sandboxed_getaddrinfo(host, port, *args, **kwargs):
        if host is None or _is_allowed(host, port):
            return _orig_getaddrinfo(host, port, *args, **kwargs)
        raise socket.gaierror(
            -2,
            "Name or service not known: external network lookups are prohibited during examinations.",
        )

    def _sandboxed_c_getaddrinfo(host, port, *args, **kwargs):
        if host is None or _is_allowed(host, port):
            return _orig_c_getaddrinfo(host, port, *args, **kwargs)
        raise socket.gaierror(
            -2,
            "Name or service not known: external network lookups are prohibited during examinations.",
        )

    def _sandboxed_gethostbyname(hostname):
        if _is_allowed(hostname):
            return _orig_gethostbyname(hostname)
        raise socket.gaierror(
            -2,
            "Name or service not known: external network lookups are prohibited during examinations.",
        )

    def _sandboxed_gethostbyname_ex(hostname):
        if _is_allowed(hostname):
            return _orig_gethostbyname_ex(hostname)
        raise socket.gaierror(
            -2,
            "Name or service not known: external network lookups are prohibited during examinations.",
        )

    def _sandboxed_gethostbyaddr(ip_address):
        if _is_allowed(ip_address):
            return _orig_gethostbyaddr(ip_address)
        raise socket.herror(1, "Unknown host")

    def _sandboxed_getnameinfo(sockaddr, flags):
        host, port = _extract_host_port(sockaddr)
        if _is_allowed(host, port):
            return _orig_getnameinfo(sockaddr, flags)
        raise socket.gaierror(
            -2,
            "Name or service not known: external network lookups are prohibited during examinations.",
        )

    def _apply():
        try:
            socket.socket.connect = _sandboxed_connect
            socket.socket.connect_ex = _sandboxed_connect_ex
            socket.socket.sendto = _sandboxed_sendto
            if _orig_sendmsg:
                socket.socket.sendmsg = _sandboxed_sendmsg
            socket.getaddrinfo = _sandboxed_getaddrinfo
            socket.gethostbyname = _sandboxed_gethostbyname
            socket.gethostbyname_ex = _sandboxed_gethostbyname_ex
            socket.gethostbyaddr = _sandboxed_gethostbyaddr
            socket.getnameinfo = _sandboxed_getnameinfo

            if "_socket" in sys.modules:
                _sock_mod = sys.modules["_socket"]
                if _orig_c_getaddrinfo is not None:
                    _sock_mod.getaddrinfo = _sandboxed_c_getaddrinfo
                _sock_mod.gethostbyname = _sandboxed_gethostbyname
                _sock_mod.gethostbyname_ex = _sandboxed_gethostbyname_ex
                _sock_mod.gethostbyaddr = _sandboxed_gethostbyaddr
                _sock_mod.getnameinfo = _sandboxed_getnameinfo
        except Exception:
            pass

    def _audit_hook(event, args):
        if event in ("socket.connect", "socket.sendto", "socket.sendmsg"):
            sock_obj = args[0] if len(args) > 0 else None
            addr = args[1] if len(args) > 1 else None
            if sock_obj is not None and _is_unix_socket(sock_obj):
                return
            if addr is not None:
                host, port = _extract_host_port(addr)
                if not _is_allowed(host, port):
                    raise OSError(
                        101,
                        "Network is unreachable: external network access is strictly prohibited during examinations.",
                    )
        elif event == "socket.getaddrinfo":
            host = args[0] if len(args) > 0 else None
            port = args[1] if len(args) > 1 else None
            if host is not None and not _is_allowed(host, port):
                raise socket.gaierror(
                    -2,
                    "Name or service not known: external network lookups are prohibited during examinations.",
                )
        elif event == "socket.gethostbyname":
            host = args[0] if len(args) > 0 else None
            if not _is_allowed(host):
                raise socket.gaierror(
                    -2,
                    "Name or service not known: external network lookups are prohibited during examinations.",
                )
        elif event == "socket.getnameinfo":
            addr = args[0] if len(args) > 0 else None
            host, port = _extract_host_port(addr)
            if not _is_allowed(host, port):
                raise socket.gaierror(
                    -2,
                    "Name or service not known: external network lookups are prohibited during examinations.",
                )

    _apply()
    try:
        sys.addaudithook(_audit_hook)
    except Exception:
        pass
    return _apply


_apply_socket_patches = _build_network_guard()

# =============================================================================
# 2. HEADLESS PLOT CAPTURE (Matplotlib / Seaborn / Pandas)
# =============================================================================
_MPL_HOOKED = False
_GCF_HOOKED = False
_PYPLOT_HOOKED = False
_INSTALLING_HOOK = False
_PLOT_LOCK = threading.Lock()
_PLOT_HOOK_LOCK = threading.Lock()
_THREAD_LOCAL = threading.local()
_SAVED_PLOTS_COUNT = 0
MAX_AUTO_PLOTS = 50
try:
    _INITIAL_CWD = os.getcwd()
except Exception:
    _INITIAL_CWD = "."


def _next_plot_filename() -> str:
    """Atomically reserve the next available plot filename in workspace root."""
    idx = 1
    while True:
        fname = os.path.join(_INITIAL_CWD, f"plot_{idx}.png")
        try:
            fd = os.open(fname, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o644)
            os.close(fd)
            return fname
        except FileExistsError:
            idx += 1


def _auto_save_figures(source="show"):
    global _SAVED_PLOTS_COUNT
    with _PLOT_LOCK:
        try:
            if "matplotlib.pyplot" not in sys.modules:
                return
            plt = sys.modules["matplotlib.pyplot"]

            # Save all open figures (Real plt.show() renders every open figure, not just active_manager)
            target_nums = list(plt.get_fignums())

            if not target_nums:
                return

            for num in target_nums:
                if _SAVED_PLOTS_COUNT >= MAX_AUTO_PLOTS:
                    try:
                        plt.close(num)
                    except Exception:
                        pass
                    continue
                fname = None
                try:
                    fig = plt.figure(num)
                    fname = _next_plot_filename()
                    fig.savefig(fname, dpi=120, bbox_inches="tight")
                    _SAVED_PLOTS_COUNT += 1
                    sys.stderr.write(f"[Plot saved to workspace: {os.path.basename(fname)}]\n")
                    sys.stderr.flush()
                except Exception:
                    # Clean up placeholder file on failure
                    if fname and os.path.exists(fname) and os.path.getsize(fname) == 0:
                        try:
                            os.unlink(fname)
                        except OSError:
                            pass
                finally:
                    try:
                        plt.close(num)
                    except Exception:
                        pass
            if _SAVED_PLOTS_COUNT >= MAX_AUTO_PLOTS:
                sys.stderr.write(
                    f"[Plot limit reached: maximum {MAX_AUTO_PLOTS} plots saved per session]\n"
                )
                sys.stderr.flush()
        except Exception:
            pass


def _custom_show(*args, **kwargs):
    _auto_save_figures(source="show")


_orig_mpl_use = None
_orig_switch_backend = None


def _safe_mpl_use(backend, *args, **kwargs):
    global _orig_mpl_use
    if str(backend).lower() not in ("agg", "svg", "pdf", "ps"):
        if _orig_mpl_use:
            return _orig_mpl_use("Agg", force=True)
        return
    if _orig_mpl_use:
        return _orig_mpl_use(backend, *args, **kwargs)


def _safe_switch(newbackend):
    global _orig_switch_backend
    if str(newbackend).lower() not in ("agg", "svg", "pdf", "ps"):
        if _orig_switch_backend:
            return _orig_switch_backend("Agg")
        return
    if _orig_switch_backend:
        return _orig_switch_backend(newbackend)


_PYPLOT_HOOK_DONE = False


def _install_pyplot_hook():
    global _GCF_HOOKED, _INSTALLING_HOOK, _orig_mpl_use, _orig_switch_backend, _PYPLOT_HOOK_DONE
    if _PYPLOT_HOOK_DONE:
        return
    with _PLOT_HOOK_LOCK:
        _install_pyplot_hook_locked()


def _install_pyplot_hook_locked():
    global _GCF_HOOKED, _INSTALLING_HOOK, _orig_mpl_use, _orig_switch_backend, _PYPLOT_HOOK_DONE
    if _INSTALLING_HOOK or _PYPLOT_HOOK_DONE:
        return
    _INSTALLING_HOOK = True
    try:
        if "matplotlib" in sys.modules:
            matplotlib = sys.modules["matplotlib"]
            if hasattr(matplotlib, "use") and matplotlib.use is not _safe_mpl_use:
                _orig_mpl_use = matplotlib.use
                try:
                    _orig_mpl_use("Agg", force=True)
                except Exception:
                    pass
                matplotlib.use = _safe_mpl_use

        if not _GCF_HOOKED and "matplotlib._pylab_helpers" in sys.modules:
            pylab_helpers = sys.modules["matplotlib._pylab_helpers"]
            if not getattr(pylab_helpers.Gcf, "_uai_thread_hooked", False):
                _orig_get_active = pylab_helpers.Gcf.get_active
                _orig_set_active = pylab_helpers.Gcf.set_active
                _orig_destroy = pylab_helpers.Gcf.destroy
                _orig_destroy_all = pylab_helpers.Gcf.destroy_all

                # Unregister original Gcf.destroy_all so it does not purge figures before auto-save
                try:
                    atexit.unregister(_orig_destroy_all)
                except Exception:
                    pass
                try:
                    atexit.unregister(pylab_helpers.Gcf.destroy_all)
                except Exception:
                    pass
                try:
                    atexit.unregister(_atexit_handler)
                except Exception:
                    pass
                atexit.register(_atexit_handler)

                @classmethod
                def _sandboxed_get_active(cls):
                    cur = getattr(_THREAD_LOCAL, "active_manager", None)
                    if cur is not None and cur.num in cls.figs:
                        return cur
                    return _orig_get_active()

                @classmethod
                def _sandboxed_set_active(cls, manager):
                    _THREAD_LOCAL.active_manager = manager
                    return _orig_set_active(manager)

                @classmethod
                def _sandboxed_destroy(cls, num):
                    cur = getattr(_THREAD_LOCAL, "active_manager", None)
                    if cur is not None:
                        target_num = num if not hasattr(num, "num") else num.num
                        if cur.num == target_num:
                            _THREAD_LOCAL.active_manager = None
                    return _orig_destroy(num)

                @classmethod
                def _sandboxed_destroy_all(cls):
                    _auto_save_figures(source="destroy_all")
                    _THREAD_LOCAL.active_manager = None
                    return _orig_destroy_all()

                pylab_helpers.Gcf.get_active = _sandboxed_get_active
                pylab_helpers.Gcf.set_active = _sandboxed_set_active
                pylab_helpers.Gcf.destroy = _sandboxed_destroy
                pylab_helpers.Gcf.destroy_all = _sandboxed_destroy_all
                pylab_helpers.Gcf._uai_thread_hooked = True
            _GCF_HOOKED = True

        if "matplotlib.pyplot" in sys.modules:
            plt = sys.modules["matplotlib.pyplot"]
            if hasattr(plt, "show") and plt.show is not _custom_show:
                plt.show = _custom_show
            if (
                hasattr(plt, "switch_backend")
                and plt.switch_backend is not _safe_switch
            ):
                _orig_switch_backend = plt.switch_backend
                plt.switch_backend = _safe_switch
        if _GCF_HOOKED and "matplotlib.pyplot" in sys.modules:
            _PYPLOT_HOOK_DONE = True
    except Exception:
        pass
    finally:
        _INSTALLING_HOOK = False


def _atexit_handler():
    _auto_save_figures(source="exit")


atexit.register(_atexit_handler)

# =============================================================================
# 3. LAZY GPU MEMORY QUOTA ENFORCEMENT (PyTorch & TensorFlow)
# =============================================================================
_TORCH_GPU_HOOKED = False
_TF_GPU_HOOKED = False
_GPU_HOOK_LOCK = threading.Lock()


def _install_torch_gpu_hook():
    """Wrap torch.cuda._lazy_init so VRAM fraction caps apply only if student code uses CUDA."""
    global _TORCH_GPU_HOOKED
    if _TORCH_GPU_HOOKED or "torch.cuda" not in sys.modules:
        return
    frac_raw = os.environ.get("UAI_GPU_MEMORY_FRACTION", "").strip()
    if not frac_raw:
        return
    try:
        frac = float(frac_raw)
    except (TypeError, ValueError):
        return
    if not (0.05 <= frac <= 0.98):
        return
    with _GPU_HOOK_LOCK:
        if _TORCH_GPU_HOOKED:
            return
        try:
            torch_cuda = sys.modules.get("torch.cuda")
            orig_lazy_init = getattr(torch_cuda, "_lazy_init", None)
            if callable(orig_lazy_init) and not getattr(torch_cuda, "_uai_gpu_hooked", False):
                def _uai_lazy_init(*args, **kwargs):
                    res = orig_lazy_init(*args, **kwargs)
                    if not getattr(torch_cuda, "_uai_vram_capped", False):
                        torch_cuda._uai_vram_capped = True
                        try:
                            if hasattr(torch_cuda, "set_per_process_memory_fraction"):
                                torch_cuda.set_per_process_memory_fraction(frac)
                        except Exception:
                            pass
                    return res

                torch_cuda._lazy_init = _uai_lazy_init
                torch_cuda._uai_gpu_hooked = True
                _TORCH_GPU_HOOKED = True
        except Exception:
            pass


def _install_tf_gpu_hook():
    """Apply memory growth + soft logical VRAM cap once when TensorFlow initializes."""
    global _TF_GPU_HOOKED
    if _TF_GPU_HOOKED or "tensorflow" not in sys.modules:
        return
    limit_raw = os.environ.get("UAI_GPU_MEMORY_LIMIT_MB", "").strip()
    if not limit_raw:
        return
    try:
        limit_mb = int(limit_raw)
    except (TypeError, ValueError):
        return
    if limit_mb < 256:
        return
    with _GPU_HOOK_LOCK:
        if _TF_GPU_HOOKED:
            return
        try:
            tf = sys.modules.get("tensorflow")
            tf_cfg = getattr(tf, "config", None) if tf is not None else None
            if tf_cfg is not None and hasattr(tf_cfg, "list_physical_devices"):
                gpus = tf_cfg.list_physical_devices("GPU")
                for gpu in gpus:
                    try:
                        tf_cfg.set_logical_device_configuration(
                            gpu,
                            [tf_cfg.LogicalDeviceConfiguration(memory_limit=limit_mb)],
                        )
                    except Exception:
                        try:
                            tf_cfg.experimental.set_memory_growth(gpu, True)
                        except Exception:
                            pass
                # Guard subsequent student calls to set_memory_growth / set_logical_device_configuration
                # against RuntimeError("Physical/Virtual devices cannot be modified after being initialized").
                exp = getattr(tf_cfg, "experimental", None)
                if exp is not None and hasattr(exp, "set_memory_growth") and not getattr(exp.set_memory_growth, "_uai_safe_wrapped", False):
                    _orig_mg = exp.set_memory_growth

                    def _safe_set_memory_growth(*a, **kw):
                        try:
                            return _orig_mg(*a, **kw)
                        except RuntimeError:
                            return None

                    _safe_set_memory_growth._uai_safe_wrapped = True
                    exp.set_memory_growth = _safe_set_memory_growth
                if hasattr(tf_cfg, "set_logical_device_configuration") and not getattr(tf_cfg.set_logical_device_configuration, "_uai_safe_wrapped", False):
                    _orig_ldc = tf_cfg.set_logical_device_configuration

                    def _safe_set_logical(*a, **kw):
                        try:
                            return _orig_ldc(*a, **kw)
                        except RuntimeError:
                            return None

                    _safe_set_logical._uai_safe_wrapped = True
                    tf_cfg.set_logical_device_configuration = _safe_set_logical
                _TF_GPU_HOOKED = True
        except Exception:
            pass


# Intercept imports to hook matplotlib as soon as it is loaded and maintain socket lockdown
_orig_import = builtins.__import__


def _sandbox_import(name, *args, **kwargs):
    mod = _orig_import(name, *args, **kwargs)
    if (
        "matplotlib" in sys.modules
        or "seaborn" in sys.modules
        or "pandas" in sys.modules
        or "matplotlib" in name
        or "pyplot" in name
    ):
        _install_pyplot_hook()
    if "torch.cuda" in sys.modules or name.startswith("torch"):
        _install_torch_gpu_hook()
    if "tensorflow" in sys.modules or name.startswith("tensorflow"):
        _install_tf_gpu_hook()
    if name in ("socket", "_socket"):
        _apply_socket_patches()
    return mod


builtins.__import__ = _sandbox_import
