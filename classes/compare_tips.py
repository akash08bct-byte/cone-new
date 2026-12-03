import cv2
import numpy as np
import os
from math import sqrt
from paths import GOOD_TIP
import json
from classes.top_threshold import read_tip_threshold,read_tip_selection
from classes.split_thread_rfdetr_model import SplitThread
split_thread = SplitThread()

# -----------------------------
# Mean LAB inside circle
# -----------------------------
def mean_lab_circle(img, circle):
    x, y, r = circle
    mask = np.zeros(img.shape[:2], np.uint8)
    cv2.circle(mask, (x, y), r, 255, -1)
    lab = cv2.cvtColor(img, cv2.COLOR_BGR2LAB).astype(np.float32)
    idx = mask == 255
    return tuple(lab[:,:,i][idx].mean() for i in range(3))

# -----------------------------
# ΔE (Lab Euclidean)
# -----------------------------
def delta_e(l1, l2):
    return sqrt(sum((l1[i] - l2[i])**2 for i in range(3)))

# -----------------------------
# MAIN: test vs GOOD FOLDER
# -----------------------------
# def compare_tips(test_img):
#     test = test_img
#     if test is None:
#         raise FileNotFoundError("Test image not found")

#     # -------------------------------------------------
#     # ✅ Load selected GOOD tip images from settings.json
#     # -------------------------------------------------
#     if not SETTINGS_JSON.exists():
#         raise FileNotFoundError(f"settings.json not found: {SETTINGS_JSON}")

#     with open(SETTINGS_JSON, "r", encoding="utf-8") as f:
#         settings = json.load(f)

#     selected_names = settings.get("tip_images_selected", [])
#     print("checking222..",selected_names)
#     if not selected_names:
#         return "BAD",0
    
#     tip_confidence = settings.get("tip_threshold",5.0)

#     # Build ref_files ONLY from selected list
#     exts = {".bmp", ".png", ".jpg", ".jpeg"}
#     ref_files = []
#     for name in selected_names:
#         p = GOOD_TIP / name
#         if p.exists() and p.suffix.lower() in exts:
#             ref_files.append(p)
#         else:
#             print(f"⚠ Missing/invalid selected tip image: {p}")

#     ref_files = sorted(ref_files)

#     if not ref_files:
#         return "BAD",0


#     # -------------------------------------------------
#     # ✅ Your existing logic continues (unchanged)
#     # -------------------------------------------------
#     thread, tip = split_thread.split_thread_tip(test)
#     lab_test = mean_lab_circle(test, tip)

#     dEs = []
#     for rf in ref_files:
#         ref = cv2.imread(str(rf))
#         if ref is None:
#             continue

#         thread, tip = split_thread.split_thread_tip(ref)
#         lab_ref = mean_lab_circle(ref, tip)

#         dE = delta_e(lab_ref, lab_test)
#         dEs.append((rf.name, dE))

#     if not dEs:
#         raise RuntimeError("All selected references failed to load/read!")

#     min_name, min_dE = min(dEs, key=lambda x: x[1])
#     print("tip_value -->", min_dE)

#     status = "GOOD" if min_dE <= int(tip_confidence) else "BAD"

#     # print("\nBEST MATCH :", min_name)
#     # print(f"MIN ΔE     : {min_dE:.2f}")
#     # print("FINAL      :", status.upper())

#     # # Save BAD image
#     if status == "BAD":
#         marked = test.copy()
#         from datetime import datetime
#         ts = datetime.now().strftime("%Y%m%d_%H%M%S_%f")[:-3]  # ms precision
#         filename = f"tip_image_{ts}"
#         tip_path = os.path.join(GOOD_TIP,filename+'.bmp')
#         cv2.imwrite(tip_path, marked)
#     #     x, y, r = circ_test
#     #     cv2.rectangle(marked, (x-r, y-r), (x+r, y+r), (0,0,255), 4)
#     #     out_path = os.path.join(BAD_SAVE_DIR, filename+'.jpg')
#     #     cv2.imwrite(out_path, marked)
#     #     print("❌ Saved BAD image:", out_path)

#     # return status, min_dE, dEs
#     return status,min_dE


def compare_tips(test_img):
    test = test_img

    if test is None:
        raise FileNotFoundError("Test image not found")

    # if not SETTINGS_JSON.exists():
    #     raise FileNotFoundError(f"settings.json not found: {SETTINGS_JSON}")

    # with open(SETTINGS_JSON, "r", encoding="utf-8") as f:
    #     settings = json.load(f)

    # selected_names = settings.get("tip_images_selected", [])
    # tip_confidence = float(settings.get("tip_threshold", 5.0))

    selected_names = read_tip_selection()
    tip_confidence = read_tip_threshold()

    if not selected_names:
        return "BAD", 0

    exts = {".bmp", ".png", ".jpg", ".jpeg"}

    # ---------------------------------------
    # Helper: Compare test with reference files
    # ---------------------------------------
    def check_references(ref_files):

        try:
            _, test_tip = split_thread.split_thread_tip(test)

            if test_tip is None:
                return False, None

            lab_test = mean_lab_circle(test, test_tip)

            dEs = []

            for rf in ref_files:

                ref = cv2.imread(str(rf))

                if ref is None:
                    continue

                try:
                    _, ref_tip = split_thread.split_thread_tip(ref)

                    if ref_tip is None:
                        continue

                    lab_ref = mean_lab_circle(ref, ref_tip)

                    dE = delta_e(lab_ref, lab_test)

                    dEs.append((rf.name, dE))

                except Exception as e:
                    print(f"Reference processing failed {rf.name}: {e}")
                    continue

            if not dEs:
                return False, None

            min_name, min_dE = min(dEs, key=lambda x: x[1])

            print(f"Best match: {min_name}")
            print(f"Minimum Delta E: {min_dE:.2f}")

            return min_dE <= tip_confidence, min_dE

        except Exception as e:
            print("Tip comparison error:", e)
            return False, None

    # ---------------------------------------
    # STEP 1: Selected GOOD images
    # ---------------------------------------
    selected_files = []

    for name in selected_names:
        p = GOOD_TIP / name

        if p.exists() and p.suffix.lower() in exts:
            selected_files.append(p)

    is_good, min_dE = check_references(selected_files)

    if is_good:
        print("Selected GOOD tip matched")
        return "GOOD", min_dE

    # ---------------------------------------
    # STEP 2: Check ALL GOOD_TIP images
    # ---------------------------------------
    all_good_files = [
        p for p in GOOD_TIP.iterdir()
        if p.is_file() and p.suffix.lower() in exts
    ]

    is_good, all_min_dE = check_references(all_good_files)

    if is_good:
        print("Matched an existing GOOD tip image.")
        print("Image will NOT be saved.")
        return "GOOD", all_min_dE

    # ---------------------------------------
    # STEP 3: No match - Save BAD image
    # ---------------------------------------
    from datetime import datetime

    ts = datetime.now().strftime("%Y%m%d_%H%M%S_%f")[:-3]

    filename = f"tip_image_{ts}.bmp"
    tip_path = GOOD_TIP / filename

    cv2.imwrite(str(tip_path), test)

    print("BAD tip image saved:", tip_path)

    return "BAD", all_min_dE if all_min_dE is not None else 0

