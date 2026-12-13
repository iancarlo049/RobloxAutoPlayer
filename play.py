#!/usr/bin/env python3
"""JJS Piano Auto Player.

    python3 play.py                 # GUI
    python3 play.py song.mid        # command line (see --help)
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

if __name__ == "__main__":
    args = sys.argv[1:]
    # The .exe has no console, so it is always the window.
    if getattr(sys, "frozen", False) or not args or args == ["--dry-run"]:
        from autopiano.gui import main
        sys.exit(main(dry_run=args == ["--dry-run"]))
    from autopiano.cli import main
    sys.exit(main(args))
