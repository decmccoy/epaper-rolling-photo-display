"""Send the photos converted by sender.prepare to every frame.

    python -m sender.send
    python -m sender.send --target living-room

Every frame uses the same panel, so one prepared album can be sent to any
number of them. The prepared directory is only read, so this can be re-run.
"""

import argparse
import logging
from pathlib import Path

from sender import common, transfer

logger = logging.getLogger("sender")

DEFAULT_CONFIG = common.REPO_ROOT / "frames.json"


def parse_args(argv=None):
    parser = argparse.ArgumentParser(
        prog="python -m sender.send",
        description="Send the bitmaps made by sender.prepare to your frames.",
    )
    parser.add_argument(
        "--target", dest="targets", action="append", metavar="NAME",
        help="Frame to send to, by its name in the config file. Repeatable. "
             "Omit, or pass 'all', to send to every frame in the file.",
    )
    parser.add_argument(
        "--config", dest="config_path", type=Path, default=DEFAULT_CONFIG,
        help=f"Frame connection settings. Default: {DEFAULT_CONFIG.name}",
    )
    parser.add_argument(
        "--force", action="store_true",
        help="Re-upload every photo, including ones the frame already has by "
             "name. Needed after a change to conversion.py, which rewrites "
             "every bitmap without changing any filename.",
    )
    parser.add_argument(
        "--verbose", "-v", action="store_true",
        help="Log extra detail.",
    )
    return parser.parse_args(argv)


def main(argv=None):
    args = parse_args(argv)
    common.configure_logging(args.verbose)

    bitmap_dir = common.PREPARED_DIR / common.BITMAP_DIR_NAME
    marker = common.PREPARED_DIR / common.COMPLETE_MARKER
    bitmaps = list(bitmap_dir.glob("*.bmp"))
    if not marker.is_file() or not bitmaps:
        logger.error(
            "No finished album in %s. Run 'python -m sender.prepare' first.",
            common.PREPARED_DIR,
        )
        return 1

    try:
        targets = transfer.read_targets(args.config_path, args.targets)
    except (FileNotFoundError, ValueError) as error:
        logger.error("%s", error)
        return 1

    logger.info(
        "Sending %d photos from %s to %d frame(s): %s",
        len(bitmaps), marker.read_text(encoding="utf-8"),
        len(targets), ", ".join(targets),
    )

    results = []
    for name, settings in targets.items():
        # Must match EPAPER_INCOMING on the frame (see pi/config.py).
        remote_dir = settings.get(
            "remote_photos_path", f"/home/{settings['username']}/epaper-data/photos"
        )

        try:
            client = transfer.connect(settings)
            try:
                uploaded, deleted, unchanged = transfer.mirror_to_pi(
                    client, bitmap_dir, remote_dir, force=args.force
                )
            finally:
                client.close()
        except Exception as error:
            # Deliberately broad: a frame that is unplugged, asleep or on a
            # different network doesn't prevent others getting photos.
            # Every failure is reported and turns into a non-zero exit below.
            logger.error("%s: %s", name, error)
            results.append((name, False, f"FAILED - {error}"))
            continue

        results.append((name, True, (
            f"{uploaded} uploaded, {deleted} deleted, "
            f"{unchanged} already there"
        )))

    logger.info("Done.")
    label_width = max(len(name) for name, _, _ in results) + 1
    for name, _, summary in results:
        logger.info("  %-*s %s", label_width, f"{name}:", summary)

    return 0 if all(ok for _, ok, _ in results) else 1


if __name__ == "__main__":
    raise SystemExit(main())
