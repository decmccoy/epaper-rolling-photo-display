"""On-computer conversion of an album of ordinary photos into bitmaps."""

import logging
import os
import time
import zipfile
from pathlib import Path
from datetime import datetime

from PIL import Image, ImageDraw, ImageOps, ImageFont
from pillow_heif import register_heif_opener

from sender import common, dither

logger = logging.getLogger(__name__)

# Lets Pillow open the HEIC files that iPhones produce.
register_heif_opener()

ACCEPTED_IMAGE_TYPES = (".heic", ".heif", ".jpg", ".jpeg", ".png")

FONT_SIZE = 20
FONT = ImageFont.load_default(size=FONT_SIZE)

# White space around the date stamp, in pixels.
STAMP_PADDING = 4

# EXIF tags. The "taken" date lives in a nested block, not the top level.
EXIF_IFD = 0x8769
DATE_TIME_ORIGINAL = 0x9003


def unzip_album(zip_path, extract_to):
    """
    Unzip an exported album.

    Parameters:
        zip_path (Path): The zip file to extract.
        extract_to (Path): Directory to extract into. Created if missing.

    Returns:
        Path: The directory the contents were extracted to.
    """
    extract_to = Path(extract_to)
    extract_to.mkdir(parents=True, exist_ok=True)

    with zipfile.ZipFile(zip_path, "r") as archive:
        archive.extractall(extract_to)

    logger.info("Extracted %s to %s", Path(zip_path).name, extract_to)
    return extract_to


def find_photos(source_dir):
    """
    Collect every usable image in a directory tree.

    Parameters:
        source_dir (Path): Directory to search, recursively.

    Returns:
        list[Path]: Sorted paths of images with a supported extension.
    """
    return sorted(
        path
        for path in Path(source_dir).rglob("*")
        if path.is_file() and path.suffix.lower() in ACCEPTED_IMAGE_TYPES
    )


def extract_photo_date(image_path):
    """
    Extract the month a photo was taken from its EXIF metadata.

    Parameters:
        image_path (Path): Source image file.

    Returns:
        str | None: Formatted date like "NOV 2023", or None if not available.
    """
    try:
        with Image.open(image_path) as image:
            taken = image.getexif().get_ifd(EXIF_IFD).get(DATE_TIME_ORIGINAL)
        if not taken:
            return None
        taken_at = datetime.strptime(taken.strip("\0 "), "%Y:%m:%d %H:%M:%S")
        return taken_at.strftime("%b %Y").upper()
    except Exception as error:
        logger.debug("No usable date in %s: %s", Path(image_path).name, error)
        return None


def convert_to_jpg(image_path, destination_folder):
    """
    Normalise any supported image to an upright RGB JPEG.

    Applies the EXIF orientation tag, without which photos taken in portrait on
    a phone arrive at the frame lying on their side.

    Parameters:
        image_path (Path): Source image.
        destination_folder (Path): Directory to write the JPEG into.

    Returns:
        Path: The path of the written JPEG.
    """
    destination_folder = Path(destination_folder)
    destination_folder.mkdir(parents=True, exist_ok=True)
    destination = destination_folder / f"{Path(image_path).stem}.jpg"

    with Image.open(image_path) as image:
        image = ImageOps.exif_transpose(image)
        image.convert("RGB").save(destination, "JPEG", quality=95)

    logger.debug("Converted %s", destination.name)
    return destination


def fit_to_panel(image_path, destination_folder, target_width, target_height):
    """
    Scale an image to fit the panel and pad it to exactly the panel's size.

    Aspect ratio is preserved and the leftover space is filled with white, which
    is the cheapest colour for the panel to render and reads as a photo border.

    Parameters:
        image_path (Path): Source JPEG.
        destination_folder (Path): Directory to write the result into.
        target_width (int): Panel width in pixels.
        target_height (int): Panel height in pixels.

    Returns:
        Path: The path of the written JPEG.
    """
    destination_folder = Path(destination_folder)
    destination_folder.mkdir(parents=True, exist_ok=True)
    destination = destination_folder / f"{Path(image_path).stem}.jpg"

    with Image.open(image_path) as image:
        scale = min(target_width / image.width, target_height / image.height)
        new_size = (max(1, round(image.width * scale)), max(1, round(image.height * scale)))
        resized = image.resize(new_size, Image.Resampling.LANCZOS)

        padded = Image.new("RGB", (target_width, target_height), (255, 255, 255))
        padded.paste(
            resized,
            ((target_width - new_size[0]) // 2, (target_height - new_size[1]) // 2),
        )
        padded.save(destination, "JPEG", quality=95)

    logger.debug("Fitted %s to %dx%d", destination.name, target_width, target_height)
    return destination


def enhance_for_panel(image_path, destination_folder):
    """
    Adjust tone, colour and sharpness so the photo survives the panel.

    See dither.enhance for the adjustments.

    Parameters:
        image_path (Path): Source JPEG, already at panel size.
        destination_folder (Path): Directory to write the result into.

    Returns:
        Path: The path of the written JPEG.
    """
    destination_folder = Path(destination_folder)
    destination_folder.mkdir(parents=True, exist_ok=True)
    destination = destination_folder / Path(image_path).name

    with Image.open(image_path) as image:
        dither.enhance(image).save(destination, "JPEG", quality=95)

    logger.debug("Enhanced %s", destination.name)
    return destination


def draw_date_stamp(bitmap, date_stamp):
    """
    Draw black and white date in a box in the bottom right corner.

    Parameters:
        bitmap (Image.Image): A mode "P" image from dither.to_panel.
        date_stamp (str): The text to draw.
    """
    black = dither.IDEAL_PALETTE.index((0, 0, 0))
    white = dither.IDEAL_PALETTE.index((255, 255, 255))

    draw = ImageDraw.Draw(bitmap)
    draw.fontmode = "1"
    left, top, right, bottom = draw.textbbox((0, 0), date_stamp, font=FONT)
    x = bitmap.width - (right - left) - STAMP_PADDING
    y = bitmap.height - (bottom - top) - STAMP_PADDING

    draw.rectangle(
        [x - STAMP_PADDING, y - STAMP_PADDING, bitmap.width, bitmap.height],
        fill=white,
    )
    draw.text((x - left, y - top), date_stamp, font=FONT, fill=black)


def to_panel_bitmap(image_path, destination_folder, date_stamp=None):
    """
    Dither an image down to the panel's seven colours and save it as a bitmap.

    Parameters:
        image_path (Path): Source JPEG, already at panel size and enhanced.
        destination_folder (Path): Directory to write the bitmap into.
        date_stamp (str | None): Date to draw in the corner. If None, nothing
            is drawn.

    Returns:
        Path: The path of the written bitmap.
    """
    destination_folder = Path(destination_folder)
    destination_folder.mkdir(parents=True, exist_ok=True)
    destination = destination_folder / f"{Path(image_path).stem}.bmp"

    with Image.open(image_path) as image:
        bitmap = dither.to_panel(image)
    if date_stamp:
        draw_date_stamp(bitmap, date_stamp)
    bitmap.save(destination)

    now = time.time()
    os.utime(destination, (now, now))

    logger.debug("Wrote %s", destination.name)
    return destination


def prepare_album(source_dir, prepared_dir, panel_width, panel_height):
    """
    Run every photo in a directory through the full conversion pipeline.

    Each bitmap is stamped with the month its photo was taken, read from the
    original's EXIF data. Photos without a date are left unstamped.

    Parameters:
        source_dir (Path): Directory of unzipped photos.
        prepared_dir (Path): Directory for the bitmaps and every
            intermediate stage.
        panel_width (int): Panel width in pixels.
        panel_height (int): Panel height in pixels.

    Returns:
        Path: Directory containing the finished bitmaps with embedded date stamps.
    """
    prepared_dir = Path(prepared_dir)
    jpg_dir = prepared_dir / "jpg"
    fitted_dir = prepared_dir / "fitted"
    enhanced_dir = prepared_dir / "enhanced"
    bitmap_dir = prepared_dir / common.BITMAP_DIR_NAME

    photos = find_photos(source_dir)
    if not photos:
        raise FileNotFoundError(
            f"No images with a supported extension found under {source_dir}. "
            f"Supported: {', '.join(ACCEPTED_IMAGE_TYPES)}"
        )

    logger.info("Preparing %d photos", len(photos))
    for index, photo in enumerate(photos, start=1):
        try:
            as_jpg = convert_to_jpg(photo, jpg_dir)
            fitted = fit_to_panel(as_jpg, fitted_dir, panel_width, panel_height)
            enhanced = enhance_for_panel(fitted, enhanced_dir)
            to_panel_bitmap(enhanced, bitmap_dir, extract_photo_date(photo))

            logger.info("[%d/%d] %s", index, len(photos), photo.name)
        except Exception as error:
            logger.warning("Skipped %s: %s", photo.name, error)

    return bitmap_dir
