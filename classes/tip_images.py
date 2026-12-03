from pathlib import Path
from tempfile import TemporaryDirectory
from time import time_ns
from uuid import uuid4

from paths import GOOD_TIP


IMAGE_SUFFIXES = {".bmp", ".jpg", ".jpeg", ".png", ".webp"}


def tip_folder():
    folder = GOOD_TIP.resolve() 
    if folder.resolve() != folder:
        raise ValueError("The tip image folder must be inside training_images.")
    folder.mkdir(parents=True, exist_ok=True)
    return folder


def list_tip_images():
    return [
        image for image in sorted(tip_folder().iterdir(), reverse=True)
        if image.suffix.lower() in IMAGE_SUFFIXES
        and image.is_file() and image.resolve() == image
    ]

