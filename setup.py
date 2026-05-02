"""
环境检查与初始化

    python setup.py
"""

import subprocess
import sys
import shutil
from pathlib import Path


def check(name: str, ok: bool, hint: str = ""):
    status = "✓" if ok else "✗"
    print(f"  {status}  {name}")
    if not ok and hint:
        print(f"       → {hint}")
    return ok


def main():
    print("=" * 50)
    print("  Douyin-to-Text 环境检查")
    print("=" * 50)
    print()

    all_ok = True

    # Python 版本
    v = sys.version_info
    all_ok &= check(
        f"Python {v.major}.{v.minor}.{v.micro}",
        v >= (3, 10),
        "需要 Python 3.10+: https://python.org",
    )

    # FFmpeg
    all_ok &= check(
        "FFmpeg",
        shutil.which("ffmpeg") is not None,
        "安装: https://ffmpeg.org/download.html 并添加到 PATH",
    )

    # Chrome 浏览器
    chrome_paths = [
        r"C:\Program Files\Google\Chrome\Application\chrome.exe",
        r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
        shutil.which("google-chrome"),
        shutil.which("google-chrome-stable"),
    ]
    has_chrome = any(
        (p and Path(p).exists()) if isinstance(p, str) and "\\" in p
        else (p is not None)
        for p in chrome_paths
    )
    all_ok &= check(
        "Google Chrome",
        has_chrome,
        "需要安装 Chrome: https://google.com/chrome\n"
        "       如果你用 Edge，改 src/shared_browser.py 中 BROWSER_CHANNEL = \"msedge\"",
    )

    # Python 包
    packages = {
        "playwright": "pip install playwright",
        "faster_whisper": "pip install faster-whisper",
        "docx": "pip install python-docx",
        "obsws_python": "pip install obsws-python",
    }

    for pkg, install_cmd in packages.items():
        try:
            __import__(pkg)
            ok = True
        except ImportError:
            ok = False
        all_ok &= check(f"Python 包: {pkg}", ok, f"安装: {install_cmd}")

    # 配置文件
    config_path = Path(__file__).parent / "config.json"
    all_ok &= check("config.json", config_path.exists(), "配置文件缺失")

    print()
    if all_ok:
        print("🎉 所有检查通过! 可以运行 python run.py 了。")
    else:
        print("⚠  部分依赖缺失，请按提示安装后重新检查。")

    return 0 if all_ok else 1


if __name__ == "__main__":
    sys.exit(main())
