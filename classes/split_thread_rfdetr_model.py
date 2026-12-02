
import cv2
import numpy as np

from pathlib import Path
from rfdetr import RFDETRSegNano
from paths import CHECKPOINT_PATH


# ==================================================
# CONFIGURATION
# ==================================================

# Trained RF-DETR model checkpoint
# CHECKPOINT_PATH = (r"checkpoint_best_ema.pth")

# Accept either a single image or a folder
IMAGE_PATH = (r"top_uv")

# Main output folder
OUTPUT_DIR = "PREDICTION_OUTPUT_TIP_UV"

# Prediction confidence threshold
CONFIDENCE_THRESHOLD = 0.25

# Model device
DEVICE = "cpu"

# Supported image formats
IMAGE_EXTENSIONS = {
    ".jpg", ".jpeg", ".png", ".bmp",
    ".webp", ".tif", ".tiff"
}


# ==================================================
# LOAD MODEL
# ==================================================

def load_model(checkpoint_path=CHECKPOINT_PATH, device=DEVICE):

    checkpoint = Path(checkpoint_path)

    if not checkpoint.is_file():
        raise FileNotFoundError(
            f"Model checkpoint not found: {checkpoint_path}"
        )

    print("Loading RF-DETR segmentation model...")

    model = RFDETRSegNano.from_checkpoint(
        str(checkpoint),
        device=device
    )

    print("Model loaded successfully!")

    return model


# ==================================================
# GET DETECTION MASKS
# ==================================================

def get_detection_masks(img, model):

    if img is None:
        raise ValueError("Image is empty.")

    # RF-DETR prediction
    detections = model.predict(
        img,
        threshold=CONFIDENCE_THRESHOLD
    )

    masks = detections.mask

    class_names = detections.data["class_name"]

    if masks is None:
        raise RuntimeError(
            "No segmentation masks returned by RF-DETR."
        )

    # Create empty masks
    cone_mask = np.zeros(
        img.shape[:2],
        dtype=bool
    )

    tip_mask = np.zeros(
        img.shape[:2],
        dtype=bool
    )

    # Process every detected instance
    for index, current_mask in enumerate(masks):

        class_name = str(class_names[index]).strip().lower()

        confidence = float(detections.confidence[index])

        current_mask = current_mask.astype(np.uint8)

        # Resize mask if necessary
        if current_mask.shape != img.shape[:2]:

            current_mask = cv2.resize(
                current_mask,
                (img.shape[1], img.shape[0]),
                interpolation=cv2.INTER_NEAREST
            )

        current_mask = current_mask.astype(bool)

        # Collect cone detections
        if class_name == "cone":

            cone_mask |= current_mask

            print(
                f"Detected: cone | "
                f"Confidence: {confidence:.2f}"
            )

        # Collect tip detections
        elif class_name == "tip":

            tip_mask |= current_mask

            print(
                f"Detected: tip | "
                f"Confidence: {confidence:.2f}"
            )

    # Validate both classes
    if not np.any(cone_mask):
        raise RuntimeError(
            "Cone not detected reliably."
        )

    if not np.any(tip_mask):
        raise RuntimeError(
            "Tip not detected reliably."
        )

    return cone_mask, tip_mask


# ==================================================
# CUT IMAGE
# ==================================================

def cut(img, mask):

    if not np.any(mask):
        raise RuntimeError(
            "Cannot cut an empty mask."
        )

    # Create output with original image dimensions
    output = np.zeros_like(img)

    # Keep only the selected object
    output[mask] = img[mask]

    return output


# ==================================================
# SPLIT THREAD AND TIP
# ==================================================

def split_thread_tip(img, model):

    if img is None:
        raise ValueError(
            "Image is empty - check the image path or camera."
        )

    # Get both segmentation masks
    cone_mask, tip_mask = get_detection_masks(
        img,
        model
    )

    # Remove tip from cone
    thread_mask = cone_mask & (~tip_mask)

    if not np.any(thread_mask):
        raise RuntimeError(
            "Thread not found after removing the tip."
        )

    # Create separate output images
    thread = cut(
        img,
        thread_mask
    )

    tip = cut(
        img,
        tip_mask
    )

    return [thread, tip]


# ==================================================
# PROCESS SINGLE IMAGE
# ==================================================

def process_image(image_file, model, thread_dir, tip_dir):

    print(f"\nProcessing: {image_file.name}")

    image = cv2.imread(str(image_file))

    if image is None:

        print("Unable to read image. Skipping...")

        return False

    try:

        # Split thread and tip
        thread, tip = split_thread_tip(
            image,
            model
        )

        # Output paths
        thread_output = (
            thread_dir /
            f"{image_file.stem}_thread.png"
        )

        tip_output = (
            tip_dir /
            f"{image_file.stem}_tip.png"
        )

        # Save thread
        if not cv2.imwrite(
            str(thread_output),
            thread
        ):
            raise RuntimeError(
                f"Unable to save thread: {thread_output}"
            )

        # Save tip
        if not cv2.imwrite(
            str(tip_output),
            tip
        ):
            raise RuntimeError(
                f"Unable to save tip: {tip_output}"
            )

        print("Saved Thread:", thread_output)

        print("Saved Tip   :", tip_output)

        return True

    except Exception as error:

        print(f"Processing failed: {error}")

        return False


# ==================================================
# MAIN EXECUTION
# ==================================================

def main():

    # ----------------------------------------------
    # INPUT HANDLING
    # ----------------------------------------------

    input_path = Path(IMAGE_PATH)

    if input_path.is_file():

        if input_path.suffix.lower() not in IMAGE_EXTENSIONS:

            raise ValueError(
                f"Unsupported image format: {input_path.suffix}"
            )

        image_files = [input_path]

    elif input_path.is_dir():

        image_files = [
            file
            for file in sorted(input_path.iterdir())
            if file.is_file()
            and file.suffix.lower() in IMAGE_EXTENSIONS
        ]

    else:

        raise FileNotFoundError(
            f"Input path not found: {IMAGE_PATH}"
        )

    if not image_files:

        raise ValueError(
            "No supported images found in the input path."
        )

    # ----------------------------------------------
    # CREATE OUTPUT FOLDERS
    # ----------------------------------------------

    output_path = Path(OUTPUT_DIR)

    thread_dir = output_path / "thread"

    tip_dir = output_path / "tip"

    thread_dir.mkdir(
        parents=True,
        exist_ok=True
    )

    tip_dir.mkdir(
        parents=True,
        exist_ok=True
    )

    # ----------------------------------------------
    # LOAD MODEL
    # ----------------------------------------------

    model = load_model()

    # ----------------------------------------------
    # PROCESS IMAGES
    # ----------------------------------------------

    total_images = len(image_files)

    success_count = 0

    failed_count = 0

    print("\n==========================================")

    print("       RF-DETR THREAD AND TIP SPLITTING")

    print("==========================================")

    print(f"Total images: {total_images}")

    for index, image_file in enumerate(
        image_files,
        start=1
    ):

        print(f"\n[{index}/{total_images}]")

        success = process_image(
            image_file,
            model,
            thread_dir,
            tip_dir
        )

        if success:

            success_count += 1

        else:

            failed_count += 1

    # ----------------------------------------------
    # FINAL SUMMARY
    # ----------------------------------------------

    print("\nAll processing completed!")


# ==================================================
# SCRIPT ENTRY POINT
# ==================================================

if __name__ == "__main__":

    main()
