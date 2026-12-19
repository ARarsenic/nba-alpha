"""Compatibility entry point for the local paper scheduler."""

import sys

from nba_alpha.cli import main

if __name__ == "__main__":
    raise SystemExit(main(["schedule", *sys.argv[1:]]))
