"""Build a single-file app for the current OS:  python packaging/build.py   (needs: pip install pyinstaller)"""
import subprocess, sys
from pathlib import Path

root = Path(__file__).resolve().parent.parent
cmd = [sys.executable, "-m", "PyInstaller", "--noconfirm", "--clean", "--onefile", "--name", "plainsight",
       "--collect-data", "plainsight",
       *[a for pkg in ("trafilatura", "justext", "courlan", "htmldate", "tld", "certifi") for a in ("--collect-all", pkg)],
       "--distpath", str(root / "dist"), "--workpath", str(root / "build"), "--specpath", str(root / "build"),
       str(root / "packaging" / "entry.py")]
sys.exit(subprocess.call(cmd, cwd=root))
