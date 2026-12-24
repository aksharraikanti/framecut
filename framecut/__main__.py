import os
import sys

# Aqua can abort in native application registration before Tk raises a Python error.
if sys.platform == "darwin" and os.environ.get("CODEX_SANDBOX"):
    sys.exit("Open Start Framecut.command from Finder in your Mac desktop session.")

os.environ["YTDLP_NO_PLUGINS"] = "1"

from .ui import main

main()
