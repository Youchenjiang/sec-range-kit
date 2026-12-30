#!/usr/bin/env python3
"""Find the number whose SHA256(prefix + number) starts with POW_ZEROS (default 6) hex zeros.

    python3 -I pow_solve.py <prefix>
"""
import hashlib
import os
import sys


def main(argv: list) -> int:
    if len(argv) != 2:
        print(__doc__, file=sys.stderr)
        return 2
    target = "0" * int(os.environ.get("POW_ZEROS", "6"))
    number = 0
    while not hashlib.sha256((argv[1] + str(number)).encode()).hexdigest().startswith(target):
        number += 1
    print("answer:", number)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
