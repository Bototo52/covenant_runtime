"""Times sealing, copying and restore-testing made-up files on this computer.

    python measure.py > measured.json

Nothing is woken: a restore test reads a stored copy back in full and compares its
fingerprint with the sealed one. Speeds depend on the computer, so running this again gives
different numbers.
"""
import hashlib
import json
import os
import platform
import shutil
import statistics
import tempfile
import time
from pathlib import Path

CHUNK = 8 * 1024 * 1024
SIZES = {"10 MB": 10_000_000, "1 GB": 1_000_000_000, "5 GB": 5_000_000_000}


def fingerprint(path):
    digest = hashlib.sha256()
    with open(path, "rb") as f:
        while block := f.read(CHUNK):
            digest.update(block)
    return digest.hexdigest()


def flush(path):
    """Write the file out and drop it from memory, so that reading it back uses the disk."""
    fd = os.open(path, os.O_RDONLY)
    try:
        os.fsync(fd)
        if hasattr(os, "posix_fadvise"):
            os.posix_fadvise(fd, 0, 0, os.POSIX_FADV_DONTNEED)
    finally:
        os.close(fd)


def timed(action):
    start = time.perf_counter()
    result = action()
    return time.perf_counter() - start, result


def measure(size, folder, repeats):
    source, copy = folder / "source", folder / "copy"
    rows = {"seal": [], "copy": [], "restore_test": []}
    for _ in range(repeats):
        with open(source, "wb") as f:
            left = size
            while left:
                block = os.urandom(min(CHUNK, left))
                f.write(block)
                left -= len(block)
        flush(source)
        seconds, sealed = timed(lambda: fingerprint(source))
        rows["seal"].append(seconds)
        flush(source)
        rows["copy"].append(timed(lambda: (shutil.copyfile(source, copy), flush(copy)))[0])
        seconds, found = timed(lambda: fingerprint(copy))
        rows["restore_test"].append(seconds)
        assert found == sealed
        with open(copy, "r+b") as f:                  # one changed byte must be noticed
            f.seek(size // 2)
            byte = f.read(1)
            f.seek(size // 2)
            f.write(bytes([byte[0] ^ 1]))
        assert fingerprint(copy) != sealed
    return {name: round(statistics.median(times), 4) for name, times in rows.items()}


def main():
    with tempfile.TemporaryDirectory(dir=os.environ.get("MEASURE_DIR")) as folder:
        seconds = {name: measure(size, Path(folder), 5 if size < 10**9 else 3)
                   for name, size in SIZES.items()}
    slowest = max(seconds["5 GB"].values())
    print(json.dumps({"computer": f"{platform.system()} {platform.machine()}, {os.cpu_count()} processors",
                      "python": platform.python_version(), "median_seconds": seconds,
                      "gb_per_second": round(5 / slowest, 3)}, indent=2))


if __name__ == "__main__":
    main()
