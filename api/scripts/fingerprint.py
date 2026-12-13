"""Fingerprint a folder (path, size, mtime, sha256 of every file) to prove a read-only step
changed nothing. Usage: python scripts/fingerprint.py <folder> [<folder> ...]"""

import hashlib
import os
import sys


def fingerprint(root: str) -> str:
    h = hashlib.sha256()
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames.sort()
        if ".git" in dirnames and dirpath == root:
            pass  # .git is included: an importer must not touch it either
        for name in sorted(filenames):
            p = os.path.join(dirpath, name)
            try:
                st = os.stat(p)
                with open(p, "rb") as f:
                    digest = hashlib.sha256(f.read()).hexdigest()
            except OSError:
                continue
            h.update(f"{os.path.relpath(p, root)}|{st.st_size}|{st.st_mtime_ns}|{digest}\n".encode())
    return h.hexdigest()


if __name__ == "__main__":
    for folder in sys.argv[1:]:
        print(fingerprint(folder), folder)
