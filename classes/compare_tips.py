import cv2
from pathlib import Path
from datetime import datetime
import numpy as np
from paths import GOOD_TIP
from classes.top_threshold import (
    read_tip_threshold,
    read_tip_selection
)


def mean_lab(img):
    if img is None or img.size == 0:
        raise ValueError("Tip image is empty.")

    lab = cv2.cvtColor(img, cv2.COLOR_BGR2LAB)
    mean = cv2.mean(lab)[:3]

    return tuple(float(v) for v in mean)


def delta_e(l1, l2):

    return sum(
        (l1[i] - l2[i]) ** 2
        for i in range(3)
    ) ** 0.5


def compare_tips(test_img):

    if test_img is None:
        raise ValueError("Test image is empty.")

    GOOD_TIP.mkdir(parents=True, exist_ok=True)

    threshold = float(read_tip_threshold())
    selected_names = read_tip_selection() or []

    exts = {".bmp", ".png", ".jpg", ".jpeg"}

    # --------------------------------
    # Get test tip LAB
    # --------------------------------

    lab_test = mean_lab(test_img)

    # --------------------------------
    # Comparison function
    # --------------------------------

    def check_references(ref_files):

        distances = []

        for ref_path in ref_files:

            ref_img = cv2.imread(str(ref_path))

            if ref_img is None:
                continue

            try:

                lab_ref = mean_lab(ref_img)

                distance = delta_e(lab_ref, lab_test)

                distances.append((ref_path.name, distance))

            except Exception as exc:
                print(f"Reference failed: {ref_path.name}: {exc}")

        if not distances:
            return None, None

        best_name, best_distance = min(
            distances,
            key=lambda item: item[1]
        )

        # print("Best reference:", best_name)
        # print(f"Delta E: {best_distance:.2f}")

        return best_distance <= threshold, best_distance

    # --------------------------------
    # STEP 1: Selected GOOD references
    # --------------------------------

    selected_files = [
        GOOD_TIP / name
        for name in selected_names
        if (GOOD_TIP / name).is_file()
        and (GOOD_TIP / name).suffix.lower() in exts
    ]

    is_good, distance = check_references(selected_files)

    if is_good is True:

        print("Selected GOOD tip matched.")

        return "GOOD", round(distance, 2)

    else:
        # --------------------------------
        # STEP 2: All GOOD references
        # --------------------------------

        all_good_files = [
            p for p in GOOD_TIP.iterdir()
            if p.is_file()
            and p.suffix.lower() in exts
            and p.name not in selected_names
        ]

        is_good, all_distance = check_references(all_good_files)

        if is_good is False:

            ts = datetime.now().strftime("%Y%m%d_%H%M%S_%f")[:-3]

            filename = f"tip_image_{ts}.bmp"

            bad_path = GOOD_TIP / filename

            if not cv2.imwrite(str(bad_path), test_img):
                raise OSError("Unable to save BAD tip image.")

            print("BAD tip image saved:", bad_path)

            return "BAD", round(
                all_distance if all_distance is not None else (
                    distance if distance is not None else 0
                ), 2
            )
        if not distance:
            distance = 0.0 
        return "BAD", round(distance, 2)


if __name__ == "__main__":
    tip_img = cv2.imread("ConeI_Data/tip_image/tip_image_20261203_231027_750.bmp")
    result,value = compare_tips(tip_img)
    print(result,value)