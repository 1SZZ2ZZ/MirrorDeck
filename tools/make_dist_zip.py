"""把打包目录压成一个 zip，名字带版本号，方便直接发出去。"""
from __future__ import annotations

import sys
import zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.paths import VERSION  # noqa: E402


def main() -> int:
    root = Path(sys.argv[1] if len(sys.argv) > 1 else "dist/pc/MirrorDeck")
    if not root.is_dir():
        print(f"找不到 {root}")
        return 1
    out = root.parent.parent / f"MirrorDeck-PC-v{VERSION}.zip"
    if out.exists():
        out.unlink()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as zf:
        for p in sorted(root.rglob("*")):
            if p.is_file():
                zf.write(p, Path(root.name) / p.relative_to(root))
    print(f"分发包：{out}（{out.stat().st_size / 1048576:.1f} MB）")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
