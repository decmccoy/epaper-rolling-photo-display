"""Colour handling for the 7-colour ACeP panel: tone adjustment and dithering.

The panel cannot show the pure RGB primaries its colour names suggest. Its
"green" is a dark olive, its "white" a light grey and its "black" a dark
purple-grey. Dithering against ideal RGB values therefore makes the wrong
choices: it sends bright greens to an ink that comes out muddy and spreads error
as if the panel had far more range than it does.

So the dither here works against a palette measured off the real panel, but the
bitmap it writes still uses the ideal RGB values. The Waveshare driver on the Pi
re-quantizes every image against those ideal values in getbuffer(), and an exact
match is the only way that remap leaves the chosen inks alone.
"""

from functools import lru_cache

import numpy as np
from PIL import Image, ImageEnhance, ImageFilter, ImageOps

# The values the panel driver expects, in the order the bitmap's indices use.
IDEAL_PALETTE = (
    (0, 0, 0),        # black
    (255, 255, 255),  # white
    (255, 0, 0),      # red
    (0, 255, 0),      # green
    (0, 0, 255),      # blue
    (255, 255, 0),    # yellow
    (255, 128, 0),    # orange
)

# What the panel actually shows for each ink, same order.
MEASURED_PALETTE = (
    (57, 48, 57),     # black
    (255, 255, 255),  # white
    (156, 72, 75),    # red
    (58, 91, 70),     # green
    (61, 59, 94),     # blue
    (208, 190, 71),   # yellow
    (177, 106, 73),   # orange
)

# How far the dither palette sits towards the measured colours: 0 is the ideal
# palette, 1 the measured one. Pimoroni default to halfway, but in testing that
# made the dither treat the green ink as far brighter than it is and avoid it
# for foliage, which then came out grey. Fully measured gave the truest colour.
DITHER_SATURATION = 1.0

# Fraction of each pixel's error passed on. Below 1 sounds like a cure for
# colour bleed, but with inks this far apart it creates dead zones: anything
# near black never builds up enough error to pick a lighter ink, so shadows
# crush to solid black.
DITHER_STRENGTH = 1.0

# Tone adjustment before dithering. Keep it gentle: a stronger push (1.3
# saturation, 1.1 contrast) turned skin into flat orange patches and shadows
# into solid black.
AUTOCONTRAST_CUTOFF = 0.5     # percent of darkest/lightest pixels to clip
SATURATION_BOOST = 1.1

# How much saturation to take out of orange.
ORANGE_REDUCTION = 0.15
ORANGE_HUE = 25
ORANGE_FULL = 10
ORANGE_FADE = 25

SHARPEN_RADIUS = 1
SHARPEN_PERCENT = 60

# Lifts the deepest shadows towards the panel's black, which is really a dark
# grey, so detail below it is not lost. 0 turns it off. Around 45 it starts to
# flatten dark clothes and tint dark hair blue.
SHADOW_LIFT = 25

# Padding is found by looking for rows and columns that are at least this white,
# allowing a few stray pixels for JPEG noise.
_BORDER_LEVEL = 250
_BORDER_NOISE = 0.02

# (dx, dy, weight). dx is mirrored on right-to-left rows.
FLOYD_STEINBERG = (
    (1, 0, 7 / 16),
    (-1, 1, 3 / 16), (0, 1, 5 / 16), (1, 1, 1 / 16),
)

# Resolution of the nearest-colour lookup table, per channel.
_LUT_LEVELS = 64


def dither_palette(saturation=DITHER_SATURATION):
    """
    Blend the ideal and measured palettes.

    Parameters:
        saturation (float): 0 for the ideal palette, 1 for the measured one.

    Returns:
        tuple[tuple[float, float, float], ...]: Seven RGB colours.
    """
    return tuple(
        tuple(m * saturation + i * (1 - saturation) for m, i in zip(measured, ideal))
        for measured, ideal in zip(MEASURED_PALETTE, IDEAL_PALETTE)
    )


def _content_box(image):
    """
    Find the photo inside its white padding.

    Returns:
        tuple[int, int, int, int] | None: A crop box, or None if all white.
    """
    not_white = (np.asarray(image) < _BORDER_LEVEL).any(axis=2)
    rows = np.flatnonzero(not_white.mean(axis=1) > _BORDER_NOISE)
    columns = np.flatnonzero(not_white.mean(axis=0) > _BORDER_NOISE)
    if not rows.size or not columns.size:
        return None
    return (
        int(columns[0]), int(rows[0]), int(columns[-1]) + 1, int(rows[-1]) + 1
    )


def _reduce_orange(image, amount):
    """
    Desaturate orange hues, keeping their brightness and all other colours.

    Parameters:
        image (Image.Image): Source RGB image.
        amount (float): Fraction of orange's saturation to remove, 0-1.

    Returns:
        Image.Image: An adjusted RGB copy, or the image itself if amount is 0.
    """
    if amount <= 0:
        return image
    rgb = np.asarray(image, dtype=np.float64)
    r, g, b = rgb[..., 0], rgb[..., 1], rgb[..., 2]
    chroma = rgb.max(axis=2) - rgb.min(axis=2)
    hue = 60 * (g - b) / np.maximum(chroma, 1)
    distance = np.abs(hue - ORANGE_HUE)
    weight = np.clip((ORANGE_FADE - distance) / (ORANGE_FADE - ORANGE_FULL), 0, 1)
    weight = np.where((r >= g) & (r >= b), weight, 0) * amount

    luma = rgb @ [0.299, 0.587, 0.114]
    result = rgb + (luma[..., None] - rgb) * weight[..., None]
    return Image.fromarray(np.clip(np.round(result), 0, 255).astype(np.uint8))


def _lift_shadows(image, lift):
    """
    Brighten only the darkest tones, leaving midtones and highlights alone.

    Channels are scaled together so colours keep their hue. The scaling is
    capped, with the remainder added as grey, so near-black noise is not
    blown up into coloured speckle.
    """
    if lift <= 0:
        return image
    rgb = np.asarray(image, dtype=np.float64)
    luma = np.maximum(rgb @ [0.299, 0.587, 0.114], 1.0)
    # A smooth maximum of the brightness and the lift, rescaled to keep white.
    lifted = np.cbrt(luma ** 3 + lift ** 3) * 255 / np.cbrt(255.0 ** 3 + lift ** 3)
    max_gain = 4
    gain = np.minimum(lifted / luma, max_gain)
    grey = np.maximum(lifted - max_gain * luma, 0)
    result = rgb * gain[..., None] + grey[..., None]
    return Image.fromarray(np.clip(np.round(result), 0, 255).astype(np.uint8))


def enhance(image):
    """
    Adjust tone and colour so a photo survives the panel's small gamut.

    White padding around the photo is left out, as it would otherwise use up
    autocontrast's highlight cutoff.

    Parameters:
        image (Image.Image): Source image at panel size.

    Returns:
        Image.Image: An adjusted RGB copy.
    """
    image = image.convert("RGB")
    box = _content_box(image)
    if box is None:
        return image

    photo = image.crop(box)
    photo = ImageOps.autocontrast(photo, cutoff=AUTOCONTRAST_CUTOFF, preserve_tone=True)
    photo = ImageEnhance.Color(photo).enhance(SATURATION_BOOST)
    photo = _reduce_orange(photo, ORANGE_REDUCTION)
    photo = photo.filter(
        ImageFilter.UnsharpMask(radius=SHARPEN_RADIUS, percent=SHARPEN_PERCENT, threshold=2)
    )
    photo = _lift_shadows(photo, SHADOW_LIFT)

    result = image.copy()
    result.paste(photo, box[:2])
    return result


def _srgb_to_linear(values):
    """Convert 0-255 sRGB values to linear light, 0-1."""
    c = np.asarray(values, dtype=np.float64) / 255.0
    return np.where(c <= 0.04045, c / 12.92, ((c + 0.055) / 1.055) ** 2.4)


def _srgb_to_lab(rgb):
    """Convert an (N, 3) array of 0-255 sRGB values to CIELAB (D65)."""
    xyz = _srgb_to_linear(rgb) @ np.array([
        [0.4124564, 0.2126729, 0.0193339],
        [0.3575761, 0.7151522, 0.1191920],
        [0.1804375, 0.0721750, 0.9503041],
    ])
    xyz /= np.array([0.95047, 1.0, 1.08883])
    f = np.where(xyz > 216 / 24389, np.cbrt(xyz), (24389 / 27 * xyz + 16) / 116)
    return np.stack([
        116 * f[:, 1] - 16,
        500 * (f[:, 0] - f[:, 1]),
        200 * (f[:, 1] - f[:, 2]),
    ], axis=1)


@lru_cache(maxsize=8)
def _nearest_lut(palette):
    """
    Build a table giving the perceptually nearest palette index for any colour.

    Nearest is measured in CIELAB, which matches how different two colours
    look far better than plain RGB distance does. Doing the conversion once for
    a grid of colours keeps it out of the per-pixel loop.

    Returns:
        bytes: Indexed by (r_level * L + g_level) * L + b_level.
    """
    levels = np.linspace(0, 255, _LUT_LEVELS)
    r, g, b = np.meshgrid(levels, levels, levels, indexing="ij")
    grid = _srgb_to_lab(np.stack([r.ravel(), g.ravel(), b.ravel()], axis=1))
    targets = _srgb_to_lab(np.array(palette, dtype=float))
    distances = ((grid[:, None, :] - targets[None, :, :]) ** 2).sum(axis=2)
    return distances.argmin(axis=1).astype(np.uint8).tobytes()


def _level_table(linear):
    """
    Build a table from a 0-1 channel value, in _LEVEL_STEPS steps, to LUT level.

    The LUT is spaced evenly in sRGB, so linear values are encoded first.
    """
    values = np.arange(_LEVEL_STEPS + 1) / _LEVEL_STEPS
    if linear:
        values = np.where(
            values <= 0.0031308, values * 12.92, 1.055 * values ** (1 / 2.4) - 0.055
        )
    return np.round(values * (_LUT_LEVELS - 1)).astype(int).tolist()


# Fine enough that the darkest linear values still reach separate LUT levels.
_LEVEL_STEPS = 4096
_LEVEL_OF_LINEAR = _level_table(linear=True)
_LEVEL_OF_SRGB = _level_table(linear=False)


def error_diffuse(image, palette, strength=DITHER_STRENGTH, linear=True):
    """
    Dither an image to a palette with serpentine Floyd-Steinberg.

    Error is spread in linear light, because that is how the eye blends
    neighbouring dots. Averaging sRGB values instead makes the result come out
    lighter than the photo, which bleaches skies and pale walls.

    Rows alternate direction, which removes the diagonal "worm" patterns a
    one-way scan leaves behind. Each pixel is clamped to the valid range before
    its error is taken, so error can never grow without limit.

    Parameters:
        image (Image.Image): Source image.
        palette (tuple): RGB colours to dither to.
        strength (float): Fraction of each pixel's error passed on.
        linear (bool): False spreads error in sRGB, as an earlier version did.

    Returns:
        bytearray: One palette index per pixel, row-major.
    """
    palette = tuple(tuple(float(v) for v in colour) for colour in palette)
    lut = _nearest_lut(palette)
    rgb = np.asarray(image.convert("RGB"), dtype=np.float64)
    if linear:
        rgb = _srgb_to_linear(rgb)
        inks = _srgb_to_linear(palette).tolist()
        level_of = _LEVEL_OF_LINEAR
    else:
        rgb = rgb / 255.0
        inks = (np.array(palette) / 255.0).tolist()
        level_of = _LEVEL_OF_SRGB
    height, width, _ = rgb.shape
    reds = rgb[..., 0].ravel().tolist()
    greens = rgb[..., 1].ravel().tolist()
    blues = rgb[..., 2].ravel().tolist()

    levels = _LUT_LEVELS
    steps = _LEVEL_STEPS
    taps = [(dx, dy, weight * strength) for dx, dy, weight in FLOYD_STEINBERG]

    out = bytearray(width * height)
    for y in range(height):
        forward = y % 2 == 0
        xs = range(width) if forward else range(width - 1, -1, -1)
        row_taps = [
            (dx if forward else -dx, dy * width, weight)
            for dx, dy, weight in taps
            if y + dy < height
        ]
        base = y * width
        for x in xs:
            p = base + x
            r = reds[p]
            g = greens[p]
            b = blues[p]
            r = 0.0 if r < 0 else 1.0 if r > 1 else r
            g = 0.0 if g < 0 else 1.0 if g > 1 else g
            b = 0.0 if b < 0 else 1.0 if b > 1 else b

            index = lut[
                (level_of[int(r * steps)] * levels + level_of[int(g * steps)]) * levels
                + level_of[int(b * steps)]
            ]
            out[p] = index

            pr, pg, pb = inks[index]
            er = r - pr
            eg = g - pg
            eb = b - pb
            for dx, row_offset, weight in row_taps:
                nx = x + dx
                if 0 <= nx < width:
                    q = p + dx + row_offset
                    reds[q] += er * weight
                    greens[q] += eg * weight
                    blues[q] += eb * weight

    return out


def indices_to_image(indices, size, palette=IDEAL_PALETTE):
    """
    Wrap palette indices in a paletted image.

    Parameters:
        indices (bytes): One palette index per pixel, row-major.
        size (tuple[int, int]): Width and height.
        palette (tuple): RGB colours for the indices. Use IDEAL_PALETTE for
            anything sent to the panel, MEASURED_PALETTE to preview it.

    Returns:
        Image.Image: A mode "P" image.
    """
    image = Image.frombytes("P", size, bytes(indices))
    image.putpalette([round(v) for colour in palette for v in colour])
    return image


def to_panel(image):
    """
    Dither an image against the panel's real colours.

    Expects an image that has already been through enhance(). That is a
    separate step so it can run before the date stamp is drawn: the stamp's
    pure white box would otherwise take up most of autocontrast's cutoff.

    Parameters:
        image (Image.Image): Source image at panel size.

    Returns:
        Image.Image: A mode "P" image using IDEAL_PALETTE, ready for the panel.
    """
    indices = error_diffuse(image, dither_palette())
    return indices_to_image(indices, image.size)


def legacy_quantize(image):
    """
    The original conversion: Pillow's Floyd-Steinberg against ideal RGB.

    Kept so --compare can show the old result next to the new one.

    Returns:
        Image.Image: A mode "P" image using IDEAL_PALETTE.
    """
    palette_image = Image.new("P", (1, 1))
    palette_image.putpalette([v for colour in IDEAL_PALETTE for v in colour])
    return image.convert("RGB").quantize(
        palette=palette_image, dither=Image.Dither.FLOYDSTEINBERG
    )


def previous_enhance(image):
    """
    The earlier, stronger enhancement. Kept only for --compare.

    Returns:
        Image.Image: An adjusted RGB copy.
    """
    image = ImageOps.autocontrast(image.convert("RGB"), cutoff=1, preserve_tone=True)
    image = ImageEnhance.Color(image).enhance(1.3)
    image = ImageEnhance.Contrast(image).enhance(1.1)
    return image.filter(ImageFilter.UnsharpMask(radius=1, percent=60, threshold=2))


def previous_to_panel(image):
    """
    The earlier dither, which spread error in sRGB. Kept only for --compare.

    Parameters:
        image (Image.Image): An image that has been through previous_enhance().

    Returns:
        Image.Image: A mode "P" image using IDEAL_PALETTE.
    """
    indices = error_diffuse(image, dither_palette(), linear=False)
    return indices_to_image(indices, image.size)


def simulate_panel(paletted):
    """
    Show roughly what a panel bitmap will look like on the real panel.

    Parameters:
        paletted (Image.Image): A mode "P" image using IDEAL_PALETTE indices.

    Returns:
        Image.Image: An RGB image in the panel's measured colours.
    """
    indices = paletted.tobytes()
    return indices_to_image(indices, paletted.size, MEASURED_PALETTE).convert("RGB")
