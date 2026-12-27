"""Opens the window. For terminal control, use: python -m voiceassist --help"""

import sys

try:
    from voiceassist.ui.app import run_gui
except ModuleNotFoundError as error:
    sys.exit(f"{error}. Activate the environment first: conda activate voiceassist (see README.md)")

if __name__ == "__main__":
    sys.exit(run_gui())
