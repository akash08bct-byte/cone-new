
import cv2
import math
import os
import json
from pathlib import Path

from classes.logging import error_log
from paths import SETTINGS_JSON


TRAINING_FRAME_WIDTH = 2448
TRAINING_FRAME_HEIGHT = 2048


class Webcam:

    def __init__(self, index=1):

        self.index = index
        self.cap = None

        self.cap = (
            cv2.VideoCapture(index, cv2.CAP_DSHOW)
            if os.name == "nt"
            else cv2.VideoCapture(index)
        )

        if not self.cap or not self.cap.isOpened():

            error_log("Webcam", "Webcam initialization failed.")
            self.cap = None
            return

        self.cap.set(
            cv2.CAP_PROP_FRAME_WIDTH,
            TRAINING_FRAME_WIDTH
        )

        self.cap.set(
            cv2.CAP_PROP_FRAME_HEIGHT,
            TRAINING_FRAME_HEIGHT
        )

        print("Webcam initialized successfully")

    def load_settings_json(self, path: Path) -> dict:

        path.parent.mkdir(parents=True, exist_ok=True)

        if not path.exists():
            path.write_text(json.dumps({}, indent=2))
            return {}

        try:
            return json.loads(path.read_text())

        except Exception as e:
            error_log("Webcam Settings", e)
            return {}

    def check_connection(self):

        return (
            self.cap is not None
            and self.cap.isOpened()
        )

    def _exposure_to_camera_value(self, exposure):

        exposure = float(exposure)

        if not math.isfinite(exposure) or exposure <= 0:
            raise ValueError("Exposure must be a positive microsecond value.")

        if os.name == "nt":

            # DirectShow: exposure is represented as log2(seconds).
            return round(math.log2(exposure / 1_000_000.0))

        # Linux V4L2 commonly uses negative exposure values,
        # not microseconds. Do not assume the Windows conversion.
        raise NotImplementedError(
            "Automatic microsecond-to-exposure conversion is only configured for Windows DirectShow."
        )

    def open(self, exposure=None):

        if not self.check_connection():
            return False

        if exposure is not None:
            return self.change_exposure(exposure, save=False)

        return True

    def change_exposure(self, exposure, save=False):

        if not self.check_connection():
            error_log("Webcam Exposure", "Camera is not connected.")
            return False

        try:

            exposure = float(exposure)

            if not math.isfinite(exposure) or exposure <= 0:
                raise ValueError("Invalid exposure value.")

            if os.name != "nt":
                raise NotImplementedError(
                    "Webcam exposure conversion is not configured for this operating system."
                )

            camera_value = self._exposure_to_camera_value(exposure)

            # Disable automatic exposure.
            auto_result = self.cap.set(
                cv2.CAP_PROP_AUTO_EXPOSURE,
                0.25
            )

            if not auto_result:
                error_log(
                    "Webcam Exposure",
                    "Unable to disable automatic exposure."
                )
                return False

            # Apply manual exposure.
            result = self.cap.set(
                cv2.CAP_PROP_EXPOSURE,
                camera_value
            )

            if not result:
                error_log(
                    "Webcam Exposure",
                    f"Camera rejected exposure value: {camera_value}"
                )
                return False

            actual_value = self.cap.get(
                cv2.CAP_PROP_EXPOSURE
            )

            print(
                f"[WEBCAM] Requested: {exposure} us | "
                f"DirectShow value: {camera_value} | "
                f"Reported value: {actual_value}"
            )

            if save:

                settings = self.load_settings_json(SETTINGS_JSON)

                settings["exposure"] = exposure

                SETTINGS_JSON.write_text(
                    json.dumps(settings, indent=2)
                )

            return True

        except Exception as e:

            error_log("Webcam Exposure Change", e)
            return False

    def get_exposure(self):

        if not self.check_connection():
            return None

        try:
            return self.cap.get(cv2.CAP_PROP_EXPOSURE)

        except Exception as e:
            error_log("Webcam Get Exposure", e)
            return None

    def capture_raw_image(self):

        if not self.check_connection():
            return None

        ok, frame = self.cap.read()

        if not ok or frame is None:
            return None

        return frame.copy()

    def close(self):

        if self.cap is not None:

            if self.cap.isOpened():
                self.cap.release()

            self.cap = None
            print("Webcam closed")

    def __del__(self):

        self.close()
