"""A Windows folder dialog started only when the editor asks for it."""

import json
import os
from pathlib import Path
import subprocess
import sys
import threading

_dialog = threading.Lock()


def pick() -> str:
    if os.name != "nt":
        raise ValueError("Wybór okienkiem jest dostępny w Windows. Wklej ścieżkę folderu.")
    if not _dialog.acquire(blocking=False):
        raise ValueError("Okno wyboru folderu jest już otwarte.")
    try:
        result = subprocess.run([sys.executable, "-m", "lightshow.folder_picker"],
                                capture_output=True, timeout=300, encoding="utf-8",
                                cwd=Path(__file__).resolve().parent.parent,
                                creationflags=subprocess.CREATE_NO_WINDOW, check=True)
        return json.loads(result.stdout)
    except subprocess.TimeoutExpired:
        raise ValueError("Zamknąłem okno wyboru folderu po pięciu minutach. Możesz otworzyć je ponownie.") from None
    except (OSError, ValueError, subprocess.CalledProcessError):
        raise ValueError("Nie udało się otworzyć okna wyboru folderu. Wklej ścieżkę folderu.") from None
    finally:
        _dialog.release()


def main() -> None:
    import tkinter
    from tkinter.filedialog import askdirectory

    root = tkinter.Tk()
    root.withdraw()
    try:
        root.attributes("-topmost", True)
        print(json.dumps(askdirectory(parent=root, title="Dodaj folder z muzyką", mustexist=True) or ""))
    finally:
        root.destroy()


if __name__ == "__main__":
    main()
