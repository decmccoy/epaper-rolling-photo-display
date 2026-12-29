"""Settings shared by the prepare and send commands."""

import logging
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent

# Written by sender.prepare, read by sender.send.
PREPARED_DIR = REPO_ROOT / "prepared"

# Folder inside the prepared directory that holds the finished bitmaps.
BITMAP_DIR_NAME = "bitmap"

# File in the prepared directory, written last, that confirms it is safe to send.
COMPLETE_MARKER = "complete.txt"


def configure_logging(verbose):
    """Log to stdout, with per-file detail if verbose is True."""
    logging.basicConfig(
        level=logging.DEBUG if verbose else logging.INFO,
        format="%(levelname)-8s %(message)s",
        stream=sys.stdout,
    )
