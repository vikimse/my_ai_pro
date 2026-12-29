"""Build the local macOS chat app against this checkout's Python environment."""

import platform
import plistlib
import subprocess
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BUILD = ROOT / "build"
APP = BUILD / "MyStock Dashboard.app"
CONTENTS = APP / "Contents"


def build():
    if not (ROOT / ".venv/bin/python").is_file():
        raise SystemExit("Install the package in .venv before building the app.")
    (CONTENTS / "MacOS").mkdir(parents=True, exist_ok=True)
    (CONTENTS / "Resources").mkdir(exist_ok=True)
    target = f"{platform.machine()}-apple-macosx14.0"
    version = tomllib.loads((ROOT / "pyproject.toml").read_text())["project"]["version"]
    info = {
        "CFBundleName": APP.stem,
        "CFBundleIconFile": "Chat.icns",
        "CFBundleExecutable": "MyStockBro",
        "CFBundleIdentifier": "local.mystockbro.chat",
        "CFBundleVersion": version,
        "CFBundleShortVersionString": version,
        "CFBundlePackageType": "APPL",
        "LSMinimumSystemVersion": "14.0",
        "NSPrincipalClass": "NSApplication",
        "NSHighResolutionCapable": True,
        "ProjectRoot": str(ROOT),
    }
    subprocess.run(
        [
            "swiftc",
            "-target",
            target,
            "-parse-as-library",
            "-swift-version",
            "5",
            "-module-cache-path",
            ROOT / ".cache/swift",
            "-o",
            CONTENTS / "MacOS/MyStockBro",
            ROOT / "desktop/MyStockBro.swift",
            ROOT / "desktop/Workflow.swift",
        ],
        check=True,
    )
    icons = BUILD / "Chat.iconset"
    icons.mkdir(exist_ok=True)
    subprocess.run(
        [
            "swift",
            "-module-cache-path",
            ROOT / ".cache/swift",
            ROOT / "desktop/Icon.swift",
            icons,
        ],
        check=True,
    )
    subprocess.run(
        ["iconutil", "-c", "icns", icons, "-o", CONTENTS / "Resources/Chat.icns"],
        check=True,
    )
    (CONTENTS / "Info.plist").write_bytes(plistlib.dumps(info))
    subprocess.run(["codesign", "--force", "--sign", "-", APP], check=True)
    print(APP)


if __name__ == "__main__":
    build()
