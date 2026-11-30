from pathlib import Path
from tempfile import TemporaryDirectory
from time import time_ns
from uuid import uuid4

from paths import TRAINING_IMG


TIP_FOLDER_NAME = "tip_image"
IMAGE_SUFFIXES = {".bmp", ".jpg", ".jpeg", ".png", ".webp"}


def tip_folder():
    folder = TRAINING_IMG.resolve() / TIP_FOLDER_NAME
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


def save_tip_image(data):
    folder = tip_folder()
    image = folder / f"tip_{time_ns()}_{uuid4().hex[:8]}.jpg"
    with TemporaryDirectory(dir=folder) as directory:
        temporary = Path(directory) / image.name
        temporary.write_bytes(data)
        temporary.replace(image)
    return image
