import cv2
import math
import os
from classes.logging import error_log

TRAINING_FRAME_WIDTH = 2448
TRAINING_FRAME_HEIGHT = 2048

# =========================================================
# 3. WEBCAM CLASS (Fallback)
# =========================================================

class Webcam:
    def __init__(self, index=1):
        self.cap = cv2.VideoCapture(index, cv2.CAP_DSHOW) if os.name == "nt" else cv2.VideoCapture(index)
        if not self.cap or not self.cap.isOpened():
            print("❌ Webcam Initialization Failed")
            self.cap = None
        else:
            self.cap.set(cv2.CAP_PROP_FRAME_WIDTH, TRAINING_FRAME_WIDTH)
            self.cap.set(cv2.CAP_PROP_FRAME_HEIGHT, TRAINING_FRAME_HEIGHT)
            print("✅ Webcam Initialized Successfully")

    def open(self, exposure=None):
        if not self.check_connection():
            return False
        if exposure is not None:
            if os.name == "nt" and exposure > 0:
                # DirectShow uses integer base-2 logarithms of seconds.
                exposure_step = round(math.log2(exposure) - math.log2(1_000_000))
                self.cap.set(cv2.CAP_PROP_AUTO_EXPOSURE, 0)
                if not self.cap.set(cv2.CAP_PROP_EXPOSURE, exposure_step):
                    error_log("Webcam exposure", f"Camera rejected {exposure:g} microseconds.")
            else:
                error_log("Webcam exposure", f"Cannot apply {exposure:g} microseconds on this backend.")
        return True

    def check_connection(self):
        return self.cap is not None and self.cap.isOpened()

    def close(self):
        if self.cap and self.cap.isOpened():
            self.cap.release()
            print("✅ Webcam closed")
        self.cap = None

    def __del__(self):
        self.close()

    def capture_raw_image(self):
        if not self.check_connection():
            return None
        ok, frame = self.cap.read()
        return frame.copy() if ok else None
