#!/usr/bin/env python3
"""Build dist/skill-library.zip for upload at claude.ai -> Customize -> Skills."""
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SRC = ROOT / "skills" / "skill-library"
OUT = ROOT / "dist" / "skill-library.zip"
SKIP = {"__pycache__", "changes.json"}


def main():
    OUT.parent.mkdir(exist_ok=True)
    with zipfile.ZipFile(OUT, "w", zipfile.ZIP_DEFLATED) as z:
        for f in sorted(SRC.rglob("*")):
            if f.is_file() and not (SKIP & set(f.relative_to(SRC).parts)) and f.suffix != ".pyc":
                z.write(f, Path("skill-library") / f.relative_to(SRC))
    print(f"{OUT} ({OUT.stat().st_size / 1e6:.1f} MB)")


if __name__ == "__main__":
    main()
