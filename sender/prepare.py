"""Unzip an album of photos and convert it to bitmaps, ready to send.

    python -m sender.prepare --zip "C:\\path\\to\\album.zip"

Nothing here touches a frame. The results stay in the prepared directory until
the next run replaces them, so the dithered bitmaps can be checked before
running sender.send.
"""

import argparse
import logging
import shutil
from pathlib import Path

from sender import common, conversion

logger = logging.getLogger("sender")

PANEL_WIDTH = 600
PANEL_HEIGHT = 448


def parse_args(argv=None):
    parser = argparse.ArgumentParser(
        prog="python -m sender.prepare",
        description="Convert an album of photos to e-paper bitmaps, ready for sender.send.",
    )
    parser.add_argument(
        "--zip", dest="zip_path", type=Path, required=True,
        help="Zip file of photos, as exported from Google Photos or similar.",
    )
    parser.add_argument(
        "--album", default=None,
        help="Subfolder inside the zip to use. Omit to use everything in it.",
    )
    parser.add_argument(
        "--compare", action="store_true",
        help="Also write a sheet per photo comparing the old and new "
             "conversions, shown in the panel's real colours. Sheets go in "
             "prepared/compare.",
    )
    parser.add_argument(
        "--verbose", "-v", action="store_true",
        help="Log every file, not just a summary per photo.",
    )
    return parser.parse_args(argv)


def main(argv=None):
    args = parse_args(argv)
    common.configure_logging(args.verbose)

    prepared_dir = common.PREPARED_DIR
    if not args.zip_path.is_file():
        logger.error("No zip file at %s", args.zip_path)
        return 1
    if args.zip_path.resolve().is_relative_to(prepared_dir.resolve()):
        logger.error(
            "%s is inside %s, which is deleted before converting. Move the zip first.",
            args.zip_path, prepared_dir,
        )
        return 1

    if prepared_dir.exists():
        logger.info("Clearing previous prepared directory %s", prepared_dir)
        (prepared_dir / common.COMPLETE_MARKER).unlink(missing_ok=True)
        shutil.rmtree(prepared_dir)

    unzipped = conversion.unzip_album(args.zip_path, prepared_dir / "unzipped")
    source = unzipped / args.album if args.album else unzipped
    if not source.exists():
        logger.error("No folder named '%s' inside the zip", args.album)
        return 1

    try:
        bitmap_dir = conversion.prepare_album(
            source, prepared_dir, PANEL_WIDTH, PANEL_HEIGHT, compare=args.compare
        )
    except FileNotFoundError as error:
        logger.error("%s", error)
        return 1

    bitmaps = list(bitmap_dir.glob("*.bmp"))
    if not bitmaps:
        logger.error("None of the photos could be converted")
        return 1

    (prepared_dir / common.COMPLETE_MARKER).write_text(
        args.zip_path.name, encoding="utf-8"
    )

    logger.info("Prepared %d bitmaps in %s", len(bitmaps), bitmap_dir)
    if args.compare:
        logger.info("Comparison sheets in %s", prepared_dir / "compare")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
