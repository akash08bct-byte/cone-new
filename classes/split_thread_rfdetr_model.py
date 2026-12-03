
import cv2
import numpy as np
from pathlib import Path
from rfdetr import RFDETRSegNano
from paths import CHECKPOINT_PATH


class SplitThread:
    def __init__(self):
        self.model = self.load_model()
    # ==================================================
    # LOAD MODEL
    # ==================================================

    def load_model(self,checkpoint_path=CHECKPOINT_PATH, device="cpu"):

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

    def get_detection_masks(self,img):

        if img is None:
            raise ValueError("Image is empty.")

        # RF-DETR prediction
        detections = self.model.predict(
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

    def cut(self,img, mask):

        if not np.any(mask):
            raise RuntimeError(
                "Cannot cut an empty mask."
            )

        # Find object coordinates
        y_coords, x_coords = np.where(mask)

        # Get bounding box
        x_min = np.min(x_coords)
        x_max = np.max(x_coords) + 1

        y_min = np.min(y_coords)
        y_max = np.max(y_coords) + 1

        # Crop object from original image
        cropped_image = img[
            y_min:y_max,
            x_min:x_max
        ]

        cropped_mask = mask[
            y_min:y_max,
            x_min:x_max
        ]

        # Calculate square dimensions
        height, width = cropped_image.shape[:2]
        square_size = max(height, width)

        # Create square output
        output = np.zeros(
            (square_size, square_size, 3),
            dtype=img.dtype
        )

        # Calculate center position
        x_offset = (square_size - width) // 2
        y_offset = (square_size - height) // 2

        # Place object at the center
        output_region = output[
            y_offset:y_offset + height,
            x_offset:x_offset + width
        ]

        output_region[cropped_mask] = cropped_image[cropped_mask]

        return output

    # ==================================================
    # SPLIT THREAD AND TIP
    # ==================================================

    def split_thread_tip(self,img):

        if img is None:
            raise ValueError(
                "Image is empty - check the image path or camera."
            )

        # Get both segmentation masks
        cone_mask, tip_mask = self.get_detection_masks(
            img
        )

        # Remove tip from cone
        thread_mask = cone_mask & (~tip_mask)

        if not np.any(thread_mask):
            raise RuntimeError(
                "Thread not found after removing the tip."
            )

        # Create separate output images
        thread = self.cut(
            img,
            thread_mask
        )

        tip = self.cut(
            img,
            tip_mask
        )

        return thread, tip



if __name__ == "__main__":
    img = cv2.imread("tip_image_20260106_120856_602.bmp")
    thread = SplitThread()
    thread.split_thread_tip(img)
    thread.split_thread_tip(img)
