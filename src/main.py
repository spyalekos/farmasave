import os
import sys

if __name__ == "__main__":
    os.environ.pop("FLET_HIDE_WINDOW_ON_START", None)
    if sys.platform == "win32":
        os.environ.setdefault("FLET_NO_IMPELLER", "true")

import flet as ft
from gui_flet import main

if __name__ == "__main__":
    ft.run(main)
