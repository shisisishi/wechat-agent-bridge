"""Silent single-instance launcher for WeChat + QQ Hybrid Todo Studio & Floating Widget.

Replaces any older running GUI instance cleanly, then forwards all CLI arguments
(such as `--app hybrid|wechat|qq` and `--mode both|widget|desktop|pill`) to `run.main()`
without any console window flash.
"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))


def _stop_previous_instances() -> None:
    if os.name != "nt":
        return
    my_pid = os.getpid()
    ps_cmd = (
        "Get-CimInstance Win32_Process | "
        f"Where-Object {{ $_.ProcessId -ne {my_pid} -and $_.Name -match '^pythonw?\\.exe$' "
        "-and $_.CommandLine -match 'wechat-agent-bridge.*(run\\.py|launch_desktop\\.pyw|desktop_todo_app)' } | "
        "ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }"
    )
    try:
        subprocess.run(
            ["powershell", "-NoProfile", "-WindowStyle", "Hidden", "-Command", ps_cmd],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            timeout=6,
            check=False,
        )
    except Exception:
        pass


def main(argv: list[str] | None = None) -> int:
    _stop_previous_instances()
    from run import main as run_main

    raw_args = list(sys.argv[1:] if argv is None else argv)
    effective_args = raw_args if raw_args else ["--app", "hybrid", "--mode", "both"]
    return int(run_main(effective_args))


if __name__ == "__main__":
    raise SystemExit(main())
