from io import BytesIO

from PIL import Image, ImageOps, UnidentifiedImageError

from app.modules.businesses.exceptions import InvalidLogoError, LogoTooLargeError

MAX_LOGO_BYTES = 5 * 1024 * 1024
# The page shows the logo at most at 80 px; 512 px still looks sharp on dense screens.
LOGO_SIDE = 512
ACCEPTED_FORMATS = {"PNG", "JPEG", "WEBP"}


def prepare_logo(data: bytes) -> bytes:
    """Check that the upload is a real PNG, JPEG or WebP and re-encode it as a small WebP.

    Re-encoding drops whatever came with the file (EXIF location, extra chunks), so only
    pixels are stored and served back.
    """
    if len(data) > MAX_LOGO_BYTES:
        raise LogoTooLargeError("Logo must have at most 5 MB")
    try:
        with Image.open(BytesIO(data)) as probe:
            if probe.format not in ACCEPTED_FORMATS:
                raise InvalidLogoError("Logo must be a PNG, JPEG or WebP image")
            probe.verify()
        # verify() leaves the image unusable: open it again to read the pixels.
        with Image.open(BytesIO(data)) as image:
            image = ImageOps.exif_transpose(image)
            image.thumbnail((LOGO_SIDE, LOGO_SIDE))
            output = BytesIO()
            image.convert("RGBA").save(output, format="WEBP", quality=90)
    except (UnidentifiedImageError, OSError, Image.DecompressionBombError) as exc:
        raise InvalidLogoError("Logo must be a PNG, JPEG or WebP image") from exc
    return output.getvalue()
