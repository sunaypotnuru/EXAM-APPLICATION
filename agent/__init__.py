"""
Online Exam Deployment - Cross-Platform Candidate Proctoring Agent Package.
Provides unified and platform-specific agent modules for Windows, Linux, and macOS.
"""

from __future__ import annotations

import agent.agent_windows as agent_windows
import agent.agent_linux as agent_linux
import agent.agent_macos as agent_macos
import agent.cross_platform_agent as cross_platform_agent

from agent.cross_platform_agent import (
    get_current_os,
    is_blacklisted,
    terminate_unauthorized_process,
    count_connected_monitors,
    compute_agent_key,
    verify_agent_key,
    get_proctor_agent,
)

__all__ = [
    "agent_windows",
    "agent_linux",
    "agent_macos",
    "cross_platform_agent",
    "get_current_os",
    "is_blacklisted",
    "terminate_unauthorized_process",
    "count_connected_monitors",
    "compute_agent_key",
    "verify_agent_key",
    "get_proctor_agent",
]
