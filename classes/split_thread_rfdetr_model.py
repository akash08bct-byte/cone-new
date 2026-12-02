
import cv2
import numpy as np
from pathlib import Path
from rfdetr import RFDETRSegNano
from paths import CHECKPOINT_PATH

# ==================================================
# LOAD MODEL
# ==================================================

def load_model(checkpoint_path=CHECKPOINT_PATH, device="cpu"):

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

def get_detection_masks(img):

    if img is None:
        raise ValueError("Image is empty.")

    # RF-DETR prediction
    detections = load_model().predict(
        img,
        threshold=0.25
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

def split_thread_tip(img):

    if img is None:
        raise ValueError(
            "Image is empty - check the image path or camera."
        )

    # Get both segmentation masks
    cone_mask, tip_mask = get_detection_masks(
        img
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



if __name__ == "__main__":
    img = cv2.imread("tip_image_20260106_120856_602.bmp")
    split_thread_tip(img)
