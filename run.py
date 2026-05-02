"""
Douyin-to-Text 一键运行

流程:
    1. 直播优先检查 → 有在播的先录直播
    2. 自动浏览视频博主 + OBS 录屏
    3. [询问] 是否现在转录
    4. 转录 → 导出 Word → 清理

用法:
    python run.py                    # 全流程（直播优先）
    python run.py --no-browse        # 跳过浏览，只处理已有视频
    python run.py --no-transcribe    # 只录不转录
    python run.py --transcribe-only  # 只转录
    python run.py --skip-live        # 跳过直播检查
    python run.py --yes              # 自动确认
"""

import argparse
import asyncio
import sys
import time

from src.config import load_config


def ask_yes(prompt: str, default_yes: bool = True, assume_yes: bool = False) -> bool:
    if assume_yes:
        return True
    hint = "[Y/n]" if default_yes else "[y/N]"
    try:
        ans = input(f"{prompt} {hint} ").strip().lower()
    except EOFError:
        return default_yes
    if not ans:
        return default_yes
    return ans in ("y", "yes")


def step_check_live():
    """直播优先:检查所有直播博主是否在播，在播就录"""
    config = load_config()
    live_creators = config.get("live_creators", [])

    if not live_creators:
        print("[直播] 未配置 live_creators，跳过")
        return False

    print("\n" + "=" * 60)
    print("  🔴 直播优先检查")
    print("=" * 60)

    from src.live import check_all_live
    recorded = asyncio.run(check_all_live())

    if recorded:
        print("\n[直播] 录制完成，继续处理视频...\n")
    else:
        print("\n[直播] 无人在播，继续处理视频...\n")

    return recorded


def step_browse():
    """
    自动浏览视频博主 + OBS 录屏。

    核心改进：每个博主单独录一个 mp4 文件。
    录完一个博主就停 OBS，下一个博主再开。
    这样转录出来的 Word 天然按博主分开。
    """
    config = load_config()
    obs_enabled = config["obs"].get("password", "") != ""

    print("\n" + "=" * 60)
    print("  📹 自动浏览视频博主（每个博主独立录制）")
    print("=" * 60)

    if obs_enabled:
        print("\n[提示] OBS 自动控制已启用，确保 OBS 已打开。")
        print("[提示] 每个博主会单独录一个 mp4 文件。\n")

        from src.recorder import start_recording, stop_recording
        from src.browser import run_per_creator

        async def on_before(creator_name):
            """每个博主开始前：启动 OBS 录制"""
            print(f"\n[OBS] 开始录制: {creator_name}")
            try:
                start_recording()
            except RuntimeError as e:
                print(f"[错误] OBS 录制启动失败: {e}")
                print(f"[继续] 跳过 {creator_name} 的录制，继续浏览")

            # 等 OBS 稳定
            await asyncio.sleep(2)

        async def on_after(creator_name):
            """每个博主结束后：停止 OBS 录制，重命名文件为 博主名_时间戳.mp4"""
            await asyncio.sleep(1)
            print(f"[OBS] 停止录制: {creator_name}")
            output_path = stop_recording()

            # 重命名文件：从 "2026-04-27 10-47-31.mp4" → "机构一手调研_2026-04-27 10-47-31.mp4"
            if output_path:
                from pathlib import Path
                old = Path(output_path)
                if old.exists() and not old.name.startswith(creator_name):
                    new_name = f"{creator_name}_{old.name}"
                    new_path = old.parent / new_name
                    try:
                        old.rename(new_path)
                        print(f"[文件] 重命名: {old.name} → {new_name}")
                    except Exception as e:
                        print(f"[文件] 重命名失败: {e}（不影响后续流程）")

            await asyncio.sleep(2)

        asyncio.run(run_per_creator(
            on_before_creator=on_before,
            on_after_creator=on_after,
        ))

    else:
        print("\n[提示] 未配置 OBS 密码，请手动操作录屏。")
        input("  >>> OBS 已开始录制后按 Enter...")

        from src.browser import run as browser_run
        asyncio.run(browser_run())

        print("\n[提示] 浏览完毕!")
        input("  >>> 停止 OBS 录制后按 Enter...")


def step_transcribe():
    print("\n" + "=" * 60)
    print("  ✍ 本地 Whisper 转录")
    print("=" * 60 + "\n")
    from src.transcriber import run as transcribe_run
    transcribe_run()


def step_export():
    print("\n" + "=" * 60)
    print("  📄 导出 Word 文档")
    print("=" * 60 + "\n")
    from src.exporter import run as export_run
    export_run()


def step_cleanup():
    config = load_config()
    if not config.get("auto_cleanup", True):
        print("\n[提示] auto_cleanup 已关闭")
        return
    print("\n" + "=" * 60)
    print("  🧹 清理视频文件")
    print("=" * 60 + "\n")
    from src.cleaner import run as clean_run
    clean_run()


def step_analyze(assume_yes: bool = False):
    """DeepSeek 大模型分析"""
    config = load_config()
    ds_config = config.get("deepseek", {})

    if not ds_config.get("api_key") or ds_config["api_key"].startswith("在这里"):
        print("\n[分析] 未配置 DeepSeek API Key，跳过大模型分析。")
        print("       配置方法: 在 config.json 中填入 deepseek.api_key")
        return

    from pathlib import Path
    prompt_finance = Path(__file__).parent / "prompt_finance.txt"
    prompt_career = Path(__file__).parent / "prompt_career.txt"
    if not prompt_finance.exists() and not prompt_career.exists():
        print("\n[分析] 提示词文件不存在，跳过大模型分析。")
        print("       请创建 prompt_finance.txt 和/或 prompt_career.txt")
        return

    if not assume_yes:
        print()
        if not ask_yes("🤖 是否用 DeepSeek 分析转录内容?", default_yes=True):
            print("[提示] 已跳过分析。之后可运行: python -m src.analyzer")
            return

    print("\n" + "=" * 60)
    print("  🤖 DeepSeek 大模型分析")
    print("=" * 60 + "\n")
    from src.analyzer import run as analyze_run
    analyze_run()


def main():
    parser = argparse.ArgumentParser(description="Douyin-to-Text")
    parser.add_argument("--no-browse", action="store_true", help="跳过浏览")
    parser.add_argument("--no-transcribe", action="store_true", help="只录不转录")
    parser.add_argument("--transcribe-only", action="store_true", help="只转录")
    parser.add_argument("--skip-live", action="store_true", help="跳过直播检查")
    parser.add_argument("-y", "--yes", action="store_true", help="自动确认")
    args = parser.parse_args()

    print("🎬 Douyin-to-Text")
    print("   直播优先 → 视频录制 → 转录 → Word\n")

    # 只转录模式
    if args.transcribe_only:
        step_transcribe()
        step_export()
        step_analyze(assume_yes=args.yes)
        step_cleanup()
        config = load_config()
        print(f"\n🎉 完成! Word 在: {config['paths']['word_dir']}")
        return

    # 1. 直播优先
    if not args.skip_live and not args.no_browse:
        step_check_live()

    # 2. 视频录制（先问要不要）
    if not args.no_browse:
        print()
        if ask_yes("📹 今天要录制视频博主吗?", default_yes=False, assume_yes=args.yes):
            step_browse()
        else:
            print("[提示] 跳过视频录制。")

    # 3. 是否转录
    if args.no_transcribe:
        print("\n[提示] --no-transcribe，录制完成。")
        print("       之后: python run.py --transcribe-only")
        return

    print()
    if not ask_yes("✍  现在开始转录吗?", default_yes=True, assume_yes=args.yes):
        print("[提示] 已跳过转录。")
        return

    # 4. 转录 → 导出 → 分析 → 清理
    step_transcribe()
    step_export()
    step_analyze(assume_yes=args.yes)
    step_cleanup()

    config = load_config()
    print(f"\n🎉 完成! Word 在: {config['paths']['word_dir']}")
    analysis_dir = config["paths"].get("analysis_dir", "")
    if analysis_dir:
        print(f"   分析报告在: {analysis_dir}")


if __name__ == "__main__":
    main()
