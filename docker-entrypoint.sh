#!/bin/sh
# =============================================================================
# ExamProctor — container entrypoint
#
# SECURITY ARCHITECTURE & PRIVILEGE NOTE (MEDIUM-003):
# This container initializes and runs as root inside its isolated container
# namespace. Root is intentionally required because:
#   1. dynamic setuid() sandbox isolation (CAN_DROP_PRIVS in polyglot_sandbox.py)
#      allocates distinct, non-root POSIX UIDs (200000+) per student to prevent
#      cross-student workspace reading or tampering.
#   2. iptables egress firewall rules require CAP_NET_ADMIN / root to enforce
#      that student programs may ONLY reach the dedicated SQL lab instances.
#
# To mitigate root execution risks:
#   - The /app tree is immutable to non-root users (chmod -R go-w /app)
#   - Workspace directories use restricted 711 permissions
#   - Secret files (.app_secret, .initial_admin_password, .sqlite3) are chmod 600
#
# Installs an egress firewall for the per-student sandbox uids: student programs
# may ONLY reach the SQL lab servers (by IP). Everything else — internet,
# Supabase, the exam API itself — is rejected. Requires cap_add: NET_ADMIN.
# =============================================================================
set -eu
BASE="${SANDBOX_UID_BASE:-200000}"
RANGE="${SANDBOX_UID_RANGE:-50000}"
END=$((BASE + RANGE - 1))

setup_firewall() {
    command -v iptables >/dev/null 2>&1 || {
        echo "[FIREWALL] iptables missing - sandbox network isolation DISABLED" >&2
        [ "${ALLOW_UNSAFE_NO_FIREWALL:-0}" = "1" ] && return 0
        return 1
    }
    if ! iptables -L OUTPUT -n >/dev/null 2>&1; then
        echo "[FIREWALL] no NET_ADMIN capability - sandbox network isolation DISABLED (add cap_add: NET_ADMIN)" >&2
        [ "${ALLOW_UNSAFE_NO_FIREWALL:-0}" = "1" ] && return 0
        return 1
    fi
    iptables -N UAI_SANDBOX 2>/dev/null || true
    iptables -F UAI_SANDBOX
    iptables -A UAI_SANDBOX -m conntrack --ctstate ESTABLISHED,RELATED -j ACCEPT 2>/dev/null \
        || iptables -A UAI_SANDBOX -m state --state ESTABLISHED,RELATED -j ACCEPT 2>/dev/null \
        || echo "[FIREWALL] conntrack/state match unavailable; continuing without established rule"
    iptables -A UAI_SANDBOX -o lo -p tcp --dport 8000 -j REJECT
    iptables -A UAI_SANDBOX -o lo -j ACCEPT
    wait_secs="${SQL_WAIT_SECONDS:-3}"
    for spec in "${MYSQL_HOST:-exam-mysql}:${MYSQL_PORT:-3306}" "${POSTGRES_HOST:-exam-postgres}:${POSTGRES_PORT:-5432}"; do
        host="${spec%:*}"; port="${spec##*:}"
        i=0
        ip=""
        while [ "$i" -lt "$wait_secs" ] && [ -z "$ip" ]; do
            ip=$(getent hosts "$host" 2>/dev/null | awk '{print $1; exit}') || true
            [ -z "$ip" ] && sleep 1
            i=$((i + 1))
        done
        if [ -n "$ip" ]; then
            for entry_ip in $(getent hosts "$host" 2>/dev/null | awk '{print $1}'); do
                iptables -A UAI_SANDBOX -d "$entry_ip" -p tcp --dport "$port" -j ACCEPT
                echo "[FIREWALL] sandbox -> $host ($entry_ip:$port) allowed"
            done
        fi
    done
    iptables -A UAI_SANDBOX -j REJECT
    while iptables -D OUTPUT -m owner --uid-owner "$BASE-$END" -j UAI_SANDBOX 2>/dev/null; do :; done
    iptables -A OUTPUT -m owner --uid-owner "$BASE-$END" -j UAI_SANDBOX
    if command -v ip6tables >/dev/null 2>&1 && ip6tables -L OUTPUT -n >/dev/null 2>&1; then
        while ip6tables -D OUTPUT -m owner --uid-owner "$BASE-$END" -j REJECT 2>/dev/null; do :; done
        ip6tables -A OUTPUT -m owner --uid-owner "$BASE-$END" -j REJECT
    fi
    echo "[FIREWALL] sandbox uids $BASE-$END isolated"
}

if ! ( set -e; setup_firewall ); then
    if [ "${ALLOW_UNSAFE_NO_FIREWALL:-0}" = "1" ]; then
        echo "[FIREWALL] Warning: ALLOW_UNSAFE_NO_FIREWALL=1 set - continuing without kernel egress firewall" >&2
    else
        echo "[FIREWALL] FATAL: sandbox egress firewall could not be configured. Refusing to start unsafe container (set ALLOW_UNSAFE_NO_FIREWALL=1 only for local dev)." >&2
        exit 1
    fi
fi
mkdir -p "${EXAM_DATA_DIR:-/app/data}/workspaces"
chmod 711 "${EXAM_DATA_DIR:-/app/data}" "${EXAM_DATA_DIR:-/app/data}/workspaces" 2>/dev/null || true

# Register any runtime-mounted NVIDIA / WSL2 CUDA shared library directories cleanly
# so TensorFlow, PyTorch, and dropped-privilege sandbox UIDs (200000+) resolve libcuda/libcudnn.
{
    for _nv_dir in /usr/lib/wsl/lib /usr/local/cuda/lib64 /usr/local/nvidia/lib64 /usr/local/nvidia/lib; do
        [ -d "$_nv_dir" ] && printf '%s\n' "$_nv_dir"
    done
    for _pip_nv in /usr/local/lib/python*/site-packages/nvidia/*/lib; do
        [ -d "$_pip_nv" ] && printf '%s\n' "$_pip_nv"
    done
} > /etc/ld.so.conf.d/01-nvidia-runtime.conf 2>/dev/null || true
ldconfig 2>/dev/null || true

# Allow dynamically allocated unprivileged sandbox UIDs (200000+) to access /dev/nvidia* GPU nodes cleanly.
for _nv_dev in /dev/nvidia* /dev/nvidia-caps/* /dev/dri/renderD*; do
    [ -e "$_nv_dev" ] && chmod a+rw "$_nv_dev" 2>/dev/null || true
done

chmod 600 "${EXAM_DATA_DIR:-/app/data}"/*.sqlite3* \
          "${EXAM_DATA_DIR:-/app/data}"/*.log* \
          "${EXAM_DATA_DIR:-/app/data}"/.*secret* \
          "${EXAM_DATA_DIR:-/app/data}"/sandbox_uids* \
          "${EXAM_DATA_DIR:-/app/data}"/.initial_admin_password 2>/dev/null || true
exec "$@"
