"""Run jwt_tool.py on Python 3.14 and later.

jwt_tool writes comment lines into its config as keys that contain ':'. The configparser of
Python 3.14 rejects such keys with InvalidWriteError, so the first-run config is never written
completely. This shim turns off that one check, then runs jwt_tool.py unchanged.

Usage: python3 jwt_tool_py314.py <same arguments as jwt_tool.py>
jwt_tool.py is looked up in $JWT_TOOL (file or folder), next to this file, in
$CTF_TOOLS/jwt_tool (default ~/ctf-tools), then in /opt/jwt_tool.
"""
import configparser
import os
import runpy
import sys
from pathlib import Path


def find_jwt_tool() -> Path:
    """Return the first jwt_tool.py found; an explicit $JWT_TOOL is the only place searched."""
    explicit = os.environ.get("JWT_TOOL")
    if explicit:
        path = Path(explicit).expanduser()
        places = [path / "jwt_tool.py" if path.is_dir() else path]
    else:
        tools = Path(os.environ.get("CTF_TOOLS") or Path.home() / "ctf-tools")
        folders = [Path(__file__).resolve().parent, tools / "jwt_tool", Path("/opt/jwt_tool")]
        places = [folder / "jwt_tool.py" for folder in folders]
    for place in places:
        if place.is_file():
            return place
    raise FileNotFoundError("jwt_tool.py not found; set JWT_TOOL to its path")


def allow_any_key() -> None:
    """Disable the key check that Python 3.14 added (no effect on older versions)."""
    # private on purpose: the check has no public switch
    configparser.RawConfigParser._validate_key_contents = lambda self, key: None  # skipcq: PYL-W0212


def main() -> None:
    """Patch configparser, then run jwt_tool.py with this script's arguments."""
    try:
        script = str(find_jwt_tool())
    except FileNotFoundError as err:
        sys.exit(str(err))
    allow_any_key()
    sys.argv = [script, *sys.argv[1:]]
    runpy.run_path(script, run_name="__main__")


if __name__ == "__main__":
    main()
