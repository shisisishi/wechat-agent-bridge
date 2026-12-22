"""CLI & GUI entry point for WeChat + QQ + WeCom 3-in-1 Agent Bridge."""

from __future__ import annotations

import argparse
import inspect
import json
import os
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))


def _supports_app_arg(fn: object) -> bool:
    try:
        src = inspect.getsource(fn)  # type: ignore[arg-type]
        return "--app" in src
    except Exception:
        return False


def build_parser() -> argparse.ArgumentParser:
    from bridge import __version__ as bridge_version

    parser = argparse.ArgumentParser(
        prog="wechat-agent-bridge",
        description=f"微信 + QQ + 企业微信（WeCom）三端融合 AI 待办与本地只读桥接工具（v{bridge_version}，支持 GitHub 一键安全更新）",
    )
    parser.add_argument(
        "--app",
        choices=["hybrid", "wechat", "qq", "wecom"],
        default="hybrid",
        help=(
            "启动应用形态: hybrid(微信+QQ+企微三端混合待办，默认) / "
            "wechat(纯微信待办) / qq(独立 QQ 待办工作台) / wecom(企业微信待办工作台)"
        ),
    )
    parser.add_argument(
        "--wecom-callback",
        action="store_true",
        help="启动企业微信（WeCom）本地只读回调与 JSON Webhook 接收网关（默认 127.0.0.1:18796）",
    )
    parser.add_argument(
        "--wecom-mode",
        choices=["auto", "callback", "local_db", "uia", "drop"],
        default="",
        help="覆盖企业微信数据源模式: auto / callback / local_db / uia / drop",
    )
    parser.add_argument(
        "--wecom-host",
        default="",
        help="企业微信只读回调网关监听主机（留空沿用 wecom_config.json，默认 127.0.0.1）",
    )
    parser.add_argument(
        "--wecom-port",
        type=int,
        default=None,
        help="企业微信只读回调网关监听端口（留空沿用 wecom_config.json，默认 18796）",
    )
    parser.add_argument(
        "--ingest",
        nargs="+",
        default=[],
        help="导入一个或多个文件/ZIP 归档并发送到运行中的 Bridge 窗口",
    )
    parser.add_argument(
        "--ingest-manifest",
        default="",
        help="导入由 Windows ShareTarget 助手生成的 manifest.json",
    )
    parser.add_argument(
        "--text",
        default="",
        help="直接导入一段聊天文本",
    )
    parser.add_argument(
        "--source",
        default="sendto",
        help="来源标识 (windows_share_target / sendto / cli / drop / wecom)",
    )
    parser.add_argument(
        "--mode",
        choices=["both", "widget", "window", "desktop", "pill"],
        default="both",
        help="桌面启动形态: both(桌面软件+小浮窗) / widget(仅置顶小浮窗) / desktop|window(仅桌面软件) / pill(边缘悬浮球)",
    )
    parser.add_argument(
        "--minimized",
        action="store_true",
        help="静默启动到边缘悬浮球模式",
    )
    parser.add_argument(
        "--detect",
        action="store_true",
        help="仅在命令行打印版本、微信 4.x、QQNT、企业微信（WeCom）本地状态、MCP 状态与本机 AI Agent 列表",
    )
    parser.add_argument(
        "--check-update",
        action="store_true",
        help="检查 GitHub 仓库最新 Release/提交版本",
    )
    parser.add_argument(
        "--update",
        action="store_true",
        help="从 GitHub 安全一键更新当前仓库（自动保护 .env、数据库与用户配置）",
    )
    parser.add_argument(
        "--force-zip",
        action="store_true",
        help="配合 --update 使用：强制通过 ZIP 覆盖更新（即使当前目录为 Git 仓库）",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        dest="as_json",
        help="配合 --check-update / --update / --install-shortcuts / --remove-shortcuts 使用：输出 JSON 格式结果",
    )
    parser.add_argument(
        "--install-shortcuts",
        action="store_true",
        help="在 Windows 桌面创建或更新快捷方式（微信实时待办 / 微信待办小浮窗，免黑框一键启动）",
    )
    parser.add_argument(
        "--remove-shortcuts",
        action="store_true",
        help="移除由本工具创建的 Windows 桌面快捷方式",
    )
    parser.add_argument(
        "--setup-mcp",
        choices=["claude", "codex", "antigravity", "all"],
        default="",
        help="一键将内置 wechat-cli MCP Server 注册到本机 AI Agent (claude / codex / antigravity / all)",
    )
    parser.add_argument(
        "--remove-mcp",
        choices=["claude", "codex", "antigravity", "all"],
        default="",
        help="从本机 AI Agent 移除 wechat-cli MCP Server 配置",
    )
    return parser


def _preprocess_argv(argv: list[str] | None) -> list[str]:
    raw = list(sys.argv[1:] if argv is None else argv)
    if raw and raw[0].strip().lower() == "wecom-gateway":
        return ["--wecom-callback", *raw[1:]]
    return raw


def main(argv: list[str] | None = None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")

    parser = build_parser()
    args = parser.parse_args(_preprocess_argv(argv))

    if args.wecom_mode:
        os.environ["WECOM_SOURCE_MODE"] = args.wecom_mode
    if args.wecom_port is not None:
        os.environ["WECOM_CALLBACK_PORT"] = str(args.wecom_port)
    if args.wecom_host:
        os.environ["WECOM_CALLBACK_HOST"] = str(args.wecom_host)

    if args.wecom_callback:
        from wecom_todo.config import load_wecom_config
        from wecom_todo.wecom_callback import run_callback_server

        wcfg = load_wecom_config()
        if args.wecom_mode:
            wcfg.source_mode = args.wecom_mode
        return int(
            run_callback_server(
                wcfg,
                host=args.wecom_host or None,
                port=args.wecom_port,
                quiet=False,
            )
        )

    if args.check_update:
        from bridge.updater import _format_check_human, check_for_updates

        info = check_for_updates(project_root=PROJECT_ROOT)
        if args.as_json:
            print(json.dumps(info, ensure_ascii=False, indent=2))
        else:
            print(_format_check_human(info))
        return 0 if info.get("ok") else 1

    if args.update:
        from bridge.updater import apply_update

        res = apply_update(PROJECT_ROOT, force_zip=args.force_zip)
        if args.as_json:
            print(json.dumps(res, ensure_ascii=False, indent=2))
        else:
            tag = "OK" if res.get("ok") else "ERR"
            print(f"[{tag}] {res.get('message', '')}")
        return 0 if res.get("ok") else 1

    if args.install_shortcuts:
        from bridge.win_integration import get_desktop_shortcuts_status, install_desktop_shortcuts

        ok, msg = install_desktop_shortcuts(PROJECT_ROOT, sys.executable)
        status = get_desktop_shortcuts_status(PROJECT_ROOT, sys.executable)
        if args.as_json:
            print(json.dumps({"ok": ok, "message": msg, "status": status}, ensure_ascii=False, indent=2))
        else:
            print(f"[{'OK' if ok else 'ERR'}] {msg}")
        return 0 if ok else 1

    if args.remove_shortcuts:
        from bridge.win_integration import remove_desktop_shortcuts

        ok, msg = remove_desktop_shortcuts()
        if args.as_json:
            print(json.dumps({"ok": ok, "message": msg}, ensure_ascii=False, indent=2))
        else:
            print(f"[{'OK' if ok else 'ERR'}] {msg}")
        return 0 if ok else 1

    if args.setup_mcp:
        from bridge.wechat_db_client import WeChatCLIService, install_mcp_client

        svc = WeChatCLIService(PROJECT_ROOT)
        svc.ensure_env_file()
        targets = ["claude", "codex", "antigravity"] if args.setup_mcp == "all" else [args.setup_mcp]
        rc = 0
        for cid in targets:
            ok, msg = install_mcp_client(cid, PROJECT_ROOT)
            print(f"[{'OK' if ok else 'ERR'}] {cid}: {msg}")
            if not ok:
                rc = 1
        return rc

    if args.remove_mcp:
        from bridge.wechat_db_client import uninstall_mcp_client

        targets = ["claude", "codex", "antigravity"] if args.remove_mcp == "all" else [args.remove_mcp]
        rc = 0
        for cid in targets:
            ok, msg = uninstall_mcp_client(cid)
            print(f"[{'OK' if ok else 'ERR'}] {cid}: {msg}")
            if not ok:
                rc = 1
        return rc

    if args.detect:
        from bridge import __version__ as bridge_version
        from bridge.agents.detector import detect_local_targets, detect_wechat_environment
        from bridge.updater import detect_install_mode
        from bridge.wechat_db_client import WeChatCLIService, detect_wechat_db_paths, get_mcp_clients_status
        from bridge.win_integration import (
            get_desktop_shortcuts_status,
            get_share_target_status,
            is_sendto_installed,
        )

        try:
            from qq_todo import __version__ as qq_version
            from qq_todo.config import detect_qq_nt_dbs

            qq_dbs = detect_qq_nt_dbs()
        except Exception:
            qq_version = "unavailable"
            qq_dbs = []

        try:
            from wecom_todo.config import discover_wxwork_accounts
            from wecom_todo.wecom_source import WeComMessageSource

            wecom_src = WeComMessageSource()
            wecom_desc = wecom_src.describe()
            wxwork_accounts = discover_wxwork_accounts()
        except Exception:
            wecom_desc = None
            wxwork_accounts = []

        w = detect_wechat_environment()
        db_info = detect_wechat_db_paths()
        svc = WeChatCLIService(PROJECT_ROOT)
        mcp_st = get_mcp_clients_status(PROJECT_ROOT)
        st = get_share_target_status()

        print(
            f"WeChat + QQ + WeCom Agent Bridge: v{bridge_version} "
            f"(qq_todo=v{qq_version}, install_mode={detect_install_mode(PROJECT_ROOT)})"
        )
        print(f"WeChat: installed={w.installed}, version={w.version}, native_share_ready={w.supports_native_share}")
        print(f"WeChat DB dir: {db_info.db_storage_dir or '(not detected)'} | self_wxid={db_info.self_wxid or '-'}")
        print(f"wechat-cli bundled: built={svc.is_built()}, url={svc.base_url}")
        print(f"QQNT nt_msg.db detected: {len(qq_dbs)} database(s)")
        for item in qq_dbs[:5]:
            kind = "plaintext" if item.get("is_plaintext") else "encrypted(SQLCipher4)"
            size_mb = float(item.get("size_bytes") or 0) / (1024 * 1024)
            print(f"  [QQ] uin={item.get('uin', '-')} | {kind} | {size_mb:.1f} MB -> {item.get('path', '')}")
        if isinstance(wecom_desc, dict):
            print(f"WeCom (企业微信): {wecom_desc.get('message', '')}")
            print(
                f"  [WeCom] callback={wecom_desc.get('callback_endpoint', '')} | "
                f"webhook={wecom_desc.get('webhook_endpoint', '')} | "
                f"drop_dir={wecom_desc.get('drop_dir', '')}"
            )
            print(f"  [WeCom] WXWork local accounts detected: {len(wxwork_accounts)}")
        else:
            print("WeCom (企业微信): unavailable")
        print("MCP clients:")
        for cid, info in mcp_st.items():
            print(f"  [{'INSTALLED' if info['installed'] else 'NOT SET  '}] {cid:<12} -> {info['config_path']}")
        print(f"ShareTarget MSIX: installed={st['installed']}, developer_mode={st['developer_mode']}")
        print(f"Explorer SendTo: installed={is_sendto_installed()}")
        sc_st = get_desktop_shortcuts_status(PROJECT_ROOT, sys.executable)
        if sc_st.get("supported"):
            sc_items = sc_st.get("items") or []
            valid_cnt = sum(1 for item in sc_items if isinstance(item, dict) and item.get("valid"))
            print(
                f"Desktop shortcuts: valid={valid_cnt}/{len(sc_items)} "
                f"(dir={sc_st.get('desktop_dir', '')})"
            )
            for item in sc_items:
                if isinstance(item, dict):
                    state = "OK     " if item.get("valid") else "REPAIR "
                    issues = ", ".join(item.get("issues") or []) or "ok"
                    print(f"  [{state}] {item.get('filename', '')} ({issues})")
        else:
            print("Desktop shortcuts: unsupported on current OS")
        print("Detected local targets:")
        for t in detect_local_targets():
            state = "ENABLED " if t.enabled else "DISABLED"
            detail = t.executable or t.vault_path or "(window)"
            print(f"  [{state}] {t.id:<16} | {t.mode:<11} | {t.name} -> {detail}")
        return 0

    mode = "pill" if args.minimized else args.mode
    if args.app == "qq":
        from qq_todo.desktop_todo_app import main as launch_qq_desktop

        qq_mode = "desktop" if mode == "window" else mode
        return int(launch_qq_desktop(["--mode", qq_mode]))

    from bridge.desktop_todo_app import main as launch_desktop

    os.environ["WECHAT_BRIDGE_APP_MODE"] = args.app
    launch_argv = ["--mode", mode]
    if _supports_app_arg(launch_desktop):
        launch_argv = ["--app", args.app, "--mode", mode]
    return int(launch_desktop(launch_argv))


if __name__ == "__main__":
    raise SystemExit(main())
