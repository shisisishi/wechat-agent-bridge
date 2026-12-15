"""Auto-detection of installed local AI Agents, Obsidian vaults, and WeChat version (Windows & macOS)."""

from __future__ import annotations

import ctypes
import json
import os
import plistlib
import re
import shutil
import struct
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

try:
    import winreg
except ImportError:  # pragma: no cover
    winreg = None  # type: ignore

from ..config import TargetConfig


@dataclass
class WeChatEnvironment:
    installed: bool = False
    version: str = ""
    install_path: str = ""
    supports_native_share: bool = False


_VERSION_DIR_RE = re.compile(r"^\d+\.\d+\.\d+(?:\.\d+)?$")


def _parse_version_tuple(version_str: str) -> tuple[int, ...]:
    nums = []
    for part in str(version_str or "").strip().split("."):
        try:
            nums.append(int(part))
        except ValueError:
            break
    return tuple(nums)


def _read_pe_file_version(exe_path: Path) -> str:
    """Read Windows PE FileVersion via version.dll (sub-ms, zero subprocess, 64-bit safe)."""
    if sys.platform != "win32" or not exe_path.is_file():
        return ""
    try:
        from ctypes import wintypes

        ver_dll = ctypes.WinDLL("version", use_last_error=True)
        get_size = ver_dll.GetFileVersionInfoSizeW
        get_size.argtypes = [wintypes.LPCWSTR, ctypes.POINTER(wintypes.DWORD)]
        get_size.restype = wintypes.DWORD

        get_info = ver_dll.GetFileVersionInfoW
        get_info.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, ctypes.c_void_p]
        get_info.restype = wintypes.BOOL

        query_val = ver_dll.VerQueryValueW
        query_val.argtypes = [
            ctypes.c_void_p,
            wintypes.LPCWSTR,
            ctypes.POINTER(ctypes.c_void_p),
            ctypes.POINTER(wintypes.UINT),
        ]
        query_val.restype = wintypes.BOOL

        dummy = wintypes.DWORD(0)
        size = int(get_size(str(exe_path), ctypes.byref(dummy)))
        if size <= 0:
            return ""
        buf = ctypes.create_string_buffer(size)
        if not get_info(str(exe_path), 0, size, buf):
            return ""
        val_ptr = ctypes.c_void_p(0)
        val_len = wintypes.UINT(0)
        if not query_val(buf, "\\", ctypes.byref(val_ptr), ctypes.byref(val_len)):
            return ""
        if not val_ptr.value or val_len.value < 16:
            return ""
        raw_fixed = ctypes.string_at(val_ptr.value, 16)
        sig, _struc_ver, ms, ls = struct.unpack("<4I", raw_fixed)
        if sig != 0xFEEF04BD:
            return ""
        return f"{(ms >> 16) & 0xFFFF}.{ms & 0xFFFF}.{(ls >> 16) & 0xFFFF}.{ls & 0xFFFF}"
    except Exception:
        return ""


def _detect_newest_version_subdir(install_dir: Path) -> str:
    """Inspect versioned subdirectories (e.g. `4.2.1.11`) inside a WeChat install directory."""
    if not install_dir.is_dir():
        return ""
    best_str = ""
    best_tuple: tuple[int, ...] = ()
    try:
        for child in install_dir.iterdir():
            if not child.is_dir():
                continue
            name = child.name.strip()
            if not _VERSION_DIR_RE.match(name):
                continue
            vt = _parse_version_tuple(name)
            if vt > best_tuple:
                best_tuple = vt
                best_str = name
    except OSError:
        pass
    return best_str


def _resolve_wechat_exe_from_path(raw_path: str) -> tuple[Path | None, Path | None]:
    if not raw_path:
        return None, None
    p = Path(raw_path)
    if p.is_file():
        return p, p.parent
    if p.is_dir():
        for exe_name in ("Weixin.exe", "WeChat.exe"):
            cand = p / exe_name
            if cand.is_file():
                return cand, p
        return None, p
    return None, None


def detect_wechat_environment() -> WeChatEnvironment:
    env = WeChatEnvironment()
    if sys.platform == "darwin":
        for app_path in (Path("/Applications/WeChat.app"), Path.home() / "Applications" / "WeChat.app"):
            if app_path.is_dir():
                env.installed = True
                env.install_path = str(app_path)
                plist_path = app_path / "Contents" / "Info.plist"
                if plist_path.is_file():
                    try:
                        with open(plist_path, "rb") as fh:
                            pl = plistlib.load(fh)
                        env.version = str(pl.get("CFBundleShortVersionString") or pl.get("CFBundleVersion") or "").strip()
                    except Exception:
                        pass
                break
        return env

    if winreg is None:
        return env

    candidate_versions: list[str] = []
    candidate_dirs: list[str] = []

    # 1. Tencent runtime registry keys (accurately track custom install roots like Weixin 4.x)
    for reg_path in (r"Software\Tencent\Weixin", r"Software\Tencent\WeChat"):
        for hive in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
            try:
                with winreg.OpenKey(hive, reg_path) as key:
                    val = str(winreg.QueryValueEx(key, "InstallPath")[0]).strip().strip('"')
                    if val:
                        env.installed = True
                        if val not in candidate_dirs:
                            candidate_dirs.append(val)
            except OSError:
                continue

    # 2. Windows Uninstall registry keys (may lag behind in-place auto-updates, so treated as one signal)
    uninstall_roots = [
        (winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\CurrentVersion\Uninstall"),
        (winreg.HKEY_LOCAL_MACHINE, r"Software\WOW6432Node\Microsoft\Windows\CurrentVersion\Uninstall"),
        (winreg.HKEY_LOCAL_MACHINE, r"Software\Microsoft\Windows\CurrentVersion\Uninstall"),
    ]
    for hive, subkey in uninstall_roots:
        try:
            with winreg.OpenKey(hive, subkey) as root:
                count = winreg.QueryInfoKey(root)[0]
                for i in range(count):
                    try:
                        name = winreg.EnumKey(root, i)
                        with winreg.OpenKey(root, name) as item:
                            display_name = str(winreg.QueryValueEx(item, "DisplayName")[0])
                            if any(k in display_name for k in ("微信", "WeChat", "Weixin")):
                                env.installed = True
                                try:
                                    dv = str(winreg.QueryValueEx(item, "DisplayVersion")[0]).strip()
                                    if dv:
                                        candidate_versions.append(dv)
                                except OSError:
                                    pass
                                try:
                                    loc = str(winreg.QueryValueEx(item, "InstallLocation")[0]).strip().strip('"')
                                    if loc and loc not in candidate_dirs:
                                        candidate_dirs.append(loc)
                                except OSError:
                                    pass
                                break
                    except OSError:
                        continue
        except OSError:
            continue

    # 3. Inspect actual Weixin.exe / WeChat.exe PE FileVersion & newest versioned subdirectory
    best_exe_dir = ""
    for raw_loc in candidate_dirs:
        exe_p, dir_p = _resolve_wechat_exe_from_path(raw_loc)
        if exe_p is not None:
            if not best_exe_dir:
                best_exe_dir = str(dir_p or exe_p.parent)
            pe_ver = _read_pe_file_version(exe_p)
            if pe_ver:
                candidate_versions.append(pe_ver)
        if dir_p is not None:
            if not best_exe_dir:
                best_exe_dir = str(dir_p)
            sub_ver = _detect_newest_version_subdir(dir_p)
            if sub_ver:
                candidate_versions.append(sub_ver)
                sub_exe = dir_p / sub_ver / "Weixin.exe"
                if sub_exe.is_file():
                    pe_sub = _read_pe_file_version(sub_exe)
                    if pe_sub:
                        candidate_versions.append(pe_sub)

    if best_exe_dir:
        env.install_path = best_exe_dir
    elif candidate_dirs:
        env.install_path = candidate_dirs[0]

    # Pick the highest valid semantic version (avoids stale Uninstall DisplayVersion on 4.2.x auto-updates)
    if candidate_versions:
        valid_vers = [v for v in candidate_versions if _parse_version_tuple(v)]
        if valid_vers:
            env.version = max(valid_vers, key=_parse_version_tuple)
        else:
            env.version = candidate_versions[0]

    if env.version:
        vt = _parse_version_tuple(env.version)
        env.supports_native_share = vt >= (4, 1, 13)
    return env


def _find_cli_executable(names: list[str]) -> str:
    for name in names:
        found = shutil.which(name)
        if found:
            return found
    # Also scan common npm/local/Homebrew bin locations explicitly (Windows & macOS Apple Silicon/Intel)
    candidates_dirs = [
        Path("/opt/homebrew/bin"),
        Path("/usr/local/bin"),
        Path.home() / ".npm-global" / "bin",
        Path.home() / ".local" / "bin",
        Path(os.environ.get("APPDATA", "")) / "npm",
        Path("C:/Program Files/nodejs"),
        Path(os.environ.get("LOCALAPPDATA", "")) / "Programs" / "nodejs",
    ]
    for d in candidates_dirs:
        if not d.exists():
            continue
        for name in names:
            for ext in ("", ".exe", ".cmd", ".ps1"):
                p = d / f"{name}{ext}"
                if p.exists():
                    return str(p)
    return ""


def _find_codex_msix_fast_registry() -> tuple[str, str]:
    """Sub-millisecond Windows Registry lookup for OpenAI.Codex MSIX (avoids spawning PowerShell)."""
    if sys.platform != "win32" or winreg is None:
        return "", ""
    reg_root = r"Software\Classes\Local Settings\Software\Microsoft\Windows\CurrentVersion\AppModel\Repository\Packages"
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, reg_root) as root:
            count = winreg.QueryInfoKey(root)[0]
            for i in range(count):
                try:
                    pkg_name = winreg.EnumKey(root, i)
                except OSError:
                    continue
                if not pkg_name.startswith("OpenAI.Codex_"):
                    continue
                try:
                    with winreg.OpenKey(root, pkg_name) as item:
                        install_loc = str(winreg.QueryValueEx(item, "PackageRootFolder")[0]).strip()
                except OSError:
                    install_loc = ""
                # PackageFamilyName is Name_PublisherId (split off version & arch)
                parts = pkg_name.split("_")
                pfn = f"{parts[0]}_{parts[-1]}" if len(parts) >= 2 else ""
                cli_path = ""
                if install_loc:
                    bundled = Path(install_loc) / "app" / "resources" / "codex.exe"
                    if bundled.exists():
                        cli_path = str(bundled)
                aumid = f"shell:AppsFolder\\{pfn}!App" if pfn else ""
                if cli_path or aumid:
                    return cli_path, aumid
    except OSError:
        pass
    return "", ""


def _find_codex_cli_and_aumid() -> tuple[str, str]:
    cli_path = _find_cli_executable(["codex.exe", "codex.cmd", "codex"])
    aumid = ""

    # Fast sub-millisecond Registry path first; fall back to PowerShell only if absent
    if sys.platform == "win32":
        reg_cli, reg_aumid = _find_codex_msix_fast_registry()
        if reg_cli and not cli_path:
            cli_path = reg_cli
        if reg_aumid:
            aumid = reg_aumid
        if cli_path or aumid:
            return cli_path, aumid

        try:
            proc = subprocess.run(
                [
                    "powershell.exe",
                    "-NoProfile",
                    "-Command",
                    "Get-AppxPackage -Name 'OpenAI.Codex' | Select-Object -First 1 InstallLocation, PackageFamilyName | ConvertTo-Json -Compress",
                ],
                capture_output=True,
                text=True,
                timeout=5,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
            out = (proc.stdout or "").strip()
            if out.startswith("{"):
                info = json.loads(out)
                install_loc = str(info.get("InstallLocation") or "").strip()
                pfn = str(info.get("PackageFamilyName") or "").strip()
                if install_loc and not cli_path:
                    bundled = Path(install_loc) / "app" / "resources" / "codex.exe"
                    if bundled.exists():
                        cli_path = str(bundled)
                if pfn:
                    aumid = f"shell:AppsFolder\\{pfn}!App"
        except Exception:
            pass

    return cli_path, aumid


def discover_obsidian_vaults() -> list[dict[str, object]]:
    """Read Obsidian's obsidian.json registry to discover local vaults cleanly in UTF-8."""
    if sys.platform == "darwin":
        cfg_path = Path.home() / "Library" / "Application Support" / "obsidian" / "obsidian.json"
    elif sys.platform == "win32":
        cfg_path = Path(os.environ.get("APPDATA", "")) / "obsidian" / "obsidian.json"
    else:
        cfg_path = Path.home() / ".config" / "obsidian" / "obsidian.json"
    if not cfg_path.exists():
        return []
    try:
        raw = json.loads(cfg_path.read_text(encoding="utf-8"))
        vaults = []
        for vid, vinfo in (raw.get("vaults") or {}).items():
            vp = Path(str(vinfo.get("path", "")))
            if vp.exists():
                vaults.append(
                    {
                        "id": vid,
                        "name": vp.name,
                        "path": str(vp),
                        "open": bool(vinfo.get("open", False)),
                        "ts": int(vinfo.get("ts", 0)),
                    }
                )
        vaults.sort(key=lambda v: (not v["open"], -int(v["ts"])))
        return vaults
    except Exception:
        return []


def detect_local_targets() -> list[TargetConfig]:
    """Build the initial list of detected local Agent targets on this Windows machine."""
    targets: list[TargetConfig] = []
    local_programs = Path(os.environ.get("LOCALAPPDATA", "")) / "Programs"

    # 1. Antigravity Desktop
    if sys.platform == "darwin":
        ag_exe = Path("/Applications/Antigravity.app")
    else:
        ag_exe = local_programs / "antigravity" / "Antigravity.exe"
    targets.append(
        TargetConfig(
            id="antigravity_gui",
            name="Antigravity 桌面端",
            kind="antigravity_gui",
            enabled=True,
            mode="gui_handoff",
            description="整理聊天记录与附件并置顶 Antigravity 窗口，按 Ctrl+V 直接开聊",
            executable=str(ag_exe) if ag_exe.exists() else "",
            process_name="Antigravity.exe",
            window_title_hint="Antigravity",
            clipboard_mode="prompt_and_chat",
        )
    )

    # 2. Codex CLI (Direct Execution)
    codex_cli, codex_aumid = _find_codex_cli_and_aumid()
    targets.append(
        TargetConfig(
            id="codex_cli",
            name="Codex CLI（直连执行）",
            kind="codex_cli",
            enabled=bool(codex_cli),
            mode="cli_exec",
            description="直接调用本机 codex exec 分析聊天记录和图片附件，实时流式输出并保存 Markdown",
            executable=codex_cli,
            extra_args=["--skip-git-repo-check"],
        )
    )

    # 3. Codex Desktop GUI Handoff
    targets.append(
        TargetConfig(
            id="codex_gui",
            name="Codex 桌面端",
            kind="codex_gui",
            enabled=bool(codex_aumid or codex_cli),
            mode="gui_handoff",
            description="打包上下文与 Prompt 到剪贴板，自动唤起本机 Codex 桌面窗口",
            executable=codex_aumid,
            process_name="Codex.exe",
            window_title_hint="Codex",
            clipboard_mode="prompt_and_chat",
        )
    )

    # 4. Claude Code CLI
    claude_cli = _find_cli_executable(["claude.cmd", "claude.exe", "claude.ps1", "claude"])
    targets.append(
        TargetConfig(
            id="claude_cli",
            name="Claude Code（直连执行）",
            kind="claude_cli",
            enabled=bool(claude_cli),
            mode="cli_exec",
            description="通过本机 claude -p 直连执行，自动挂载归档目录读取全部附件并输出纪要",
            executable=claude_cli,
        )
    )

    # 5. OpenClaw CLI
    openclaw_cli = _find_cli_executable(["openclaw.cmd", "openclaw.exe", "openclaw.ps1", "openclaw"])
    targets.append(
        TargetConfig(
            id="openclaw_cli",
            name="OpenClaw（直连执行）",
            kind="openclaw_cli",
            enabled=bool(openclaw_cli),
            mode="cli_exec",
            description="通过本机 openclaw agent --message-file 将聊天内容发给你的 OpenClaw Agent",
            executable=openclaw_cli,
        )
    )

    # 6. Obsidian Knowledge Vault
    vaults = discover_obsidian_vaults()
    primary_vault = str(vaults[0]["path"]) if vaults else ""
    targets.append(
        TargetConfig(
            id="obsidian_vault",
            name=f"Obsidian 知识库" + (f" ({vaults[0]['name']})" if vaults else ""),
            kind="obsidian",
            enabled=bool(primary_vault),
            mode="obsidian",
            description="将聊天记录与图片附件沉淀为带 YAML 属性的 Obsidian Markdown 笔记",
            vault_path=primary_vault,
            subfolder="WeChatInbox",
            open_after_save=True,
        )
    )

    # 7. Grok Bot Desktop (optional, if present on user's PC)
    grok_dir = local_programs / "Grok Bot"
    if grok_dir.exists():
        grok_exes = list(grok_dir.glob("*.exe"))
        grok_exe = str(grok_exes[0]) if grok_exes else ""
        targets.append(
            TargetConfig(
                id="grokbot_gui",
                name="Grok Bot 桌面端",
                kind="custom_gui",
                enabled=bool(grok_exe),
                mode="gui_handoff",
                description="整理上下文并唤起本机 Grok Bot 桌面端直接粘贴",
                executable=grok_exe,
                process_name=Path(grok_exe).name if grok_exe else "Grok Bot.exe",
                window_title_hint="Grok",
                clipboard_mode="prompt_and_chat",
            )
        )

    return targets
