import hashlib
import os
import sys

prefix = sys.argv[1]
zeros = int(os.environ.get("POW_ZEROS", "6"))
i = 0
while not hashlib.sha256((prefix + str(i)).encode()).hexdigest().startswith("0" * zeros):
    i += 1
print("answer:", i)
