"""Measure how fast the organizer plans and moves a large, messy folder.

    python scripts/benchmark.py            # 10,000 files
    python scripts/benchmark.py 50000      # custom size

Everything happens in a temporary folder that is deleted afterwards.
"""

from __future__ import annotations

import random
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from file_organizer import Options, Organizer  # noqa: E402

SAMPLES = {
    ".jpg": b"\xff\xd8\xff\xe0" + b"j" * 2000,
    ".png": b"\x89PNG\r\n\x1a\n" + b"p" * 3000,
    ".pdf": b"%PDF-1.7\n" + b"d" * 8000,
    ".mp3": b"ID3" + b"m" * 5000,
    ".txt": b"notes " * 100,
    ".zip": b"PK\x05\x06" + b"\x00" * 18,
    ".docx": b"PK\x03\x04" + b"w" * 4000,
    "": b"\x89PNG\r\n\x1a\n" + b"n" * 500,  # extension-less: detected from content
}


def main() -> None:
    count = int(sys.argv[1]) if len(sys.argv) > 1 else 10_000
    rng = random.Random(42)
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        exts = list(SAMPLES)
        for i in range(count):
            ext = rng.choice(exts)
            data = SAMPLES[ext]
            if rng.random() > 0.05:  # ~5% exact duplicates
                data += str(i).encode()
            (root / f"file_{i:06d}{ext}").write_bytes(data)

        org = Organizer()
        t0 = time.perf_counter()
        org.plan(root, Options())
        t1 = time.perf_counter()
        plan = org.plan(root, Options())
        t2 = time.perf_counter()
        result = org.execute(plan)
        t3 = time.perf_counter()

    print(f"files:      {count:,}")
    print(f"plan, cold: {t1 - t0:6.2f} s  ({count / (t1 - t0):,.0f} files/s)"
          "  <- first read of brand-new files; antivirus scanning dominates on Windows")
    print(f"plan, warm: {t2 - t1:6.2f} s  ({count / (t2 - t1):,.0f} files/s)"
          "  <- typical for files that already existed")
    print(f"execute:    {t3 - t2:6.2f} s  ({len(result.moved) / (t3 - t2):,.0f} moves/s)")
    print(f"duplicates: {plan.count('duplicate'):,}")
    print(f"errors:     {len(result.errors)}")


if __name__ == "__main__":
    main()
