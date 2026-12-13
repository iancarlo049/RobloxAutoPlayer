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
    if not args or args == ["--dry-run"]:  # no file given: open the window
        from autopiano.gui import main
        sys.exit(main(dry_run=bool(args)))
    from autopiano.cli import main
    sys.exit(main(args))
