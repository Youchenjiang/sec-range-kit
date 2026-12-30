"""The jwt_tool shim lets configparser write the keys that Python 3.14 rejects."""
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SHIM = Path(__file__).resolve().parents[1] / "rangekit" / "ctf" / "helpers" / "jwt_tool_py314.py"

# Same pattern as jwt_tool: a comment line with ':' stored as a key without a value.
FAKE_TOOL = """
import configparser, sys
config = configparser.ConfigParser(allow_no_value=True)
config.optionxform = str
config["crypto"] = {"# note: a comment": None, "key": "value"}
with open(sys.argv[1], "w") as out:
    config.write(out)
print(" ".join(sys.argv[2:]))
"""


class JwtToolShimTests(unittest.TestCase):
    @staticmethod
    def run_shim(tool: Path, *args: str) -> subprocess.CompletedProcess:
        env = {**os.environ, "JWT_TOOL": str(tool)}
        return subprocess.run([sys.executable, str(SHIM), *args], env=env,
                              capture_output=True, text=True, timeout=30, check=False)

    def test_config_is_written_and_arguments_are_passed(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            (folder / "jwt_tool.py").write_text(FAKE_TOOL, encoding="utf-8")
            config = folder / "config.ini"
            res = self.run_shim(folder, str(config), "-X", "a")
            self.assertEqual(0, res.returncode, res.stderr)
            self.assertEqual("-X a", res.stdout.strip())
            self.assertIn("key = value", config.read_text(encoding="utf-8"))

    def test_missing_tool_is_reported(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            res = self.run_shim(Path(tmp))
            self.assertEqual(1, res.returncode)
            self.assertIn("set JWT_TOOL", res.stderr)


if __name__ == "__main__":
    unittest.main()
