import multiprocessing
import sys

if __name__ == "__main__":
    multiprocessing.freeze_support()
    # Windows pipes can default to a legacy code page; Electron reads UTF-8 logs.
    for stream in (sys.stdout, sys.stderr):
        if stream is not None:
            stream.reconfigure(encoding="utf-8", errors="backslashreplace")
    from celltide.client.main import main

    main()
