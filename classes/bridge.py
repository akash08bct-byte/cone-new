import json,math
import shutil
import sqlite3
import sys
from pathlib import Path
from PyQt5.QtCore import QObject, pyqtSlot, pyqtSignal, QThread, QTimer, QUrl, QProcess
import time
import threading
from queue import Empty, SimpleQueue
import cv2
import base64
from classes.split_thread_rfdetr_model import SplitThread
from classes.shifts import add_shift, list_shifts, remove_shift
from classes.PreB7 import prediction_process
from classes.tip_images import  list_tip_images
from classes.top_threshold import (
    LIGHT_EXPOSURE_KEYS,
    read_exposure_limits, read_tip_selection, write_tip_selection,
    read_setup_setting, read_tip_threshold, read_top_white_threshold,read_top_uv_threshold,
    write_setup_setting, write_tip_threshold, write_top_white_threshold,write_top_uv_threshold,read_jobid
)
from classes.plc import uv_light_result, white_light_result, ensure_connected, white_light_signal, uv_light_signal
# Project Imports
from paths import (
    APP_DIR, TRAINING_PAGE, CONTROLLER_PAGE, INDEX_PAGE, SETTINGS_PAGE, SETTINGS_JSON,
    TRAINING_IMG, MODELS_DIR, RUN_DIR,DEFECT_IMAGES
)
from classes.database import create_cone_entry,update_cone_entry

# ✅ CHANGED: Import HikRobotCamera instead of BaslerCamera
from classes.webcam import Webcam
from classes.logging import error_log


def j(d):
    try:
        return json.dumps(d, separators=(",", ":"))
    except Exception as e:
        error_log("J()",e)
        return json.dumps({"ok": False, "message": f"JSON error: {e}"})




def encode_jpg(image):
    success, buffer = cv2.imencode(".jpg", image)
    return base64.b64encode(buffer.tobytes()).decode("utf-8") if success else None


class CameraGrabWorker(QObject):
    frame_signal = pyqtSignal(str)
    cone_tip = pyqtSignal(str)
    status = pyqtSignal(str)
    training_capture_signal = pyqtSignal(str, object)

    # Sends prediction result to Bridge
    prediction_finished = pyqtSignal(str)

    def __init__(self, cam_factory_func, view=None,
                 mode="live"):
        super().__init__()

        self._cam_factory = cam_factory_func
        self._running = False
        self._cam = None
        self.view = view

        self.mode = mode
        self.prediction_requests = SimpleQueue()

        self.latest_frame = None
        self.frame_lock = threading.Lock()
        self.open_failed = False

        self.cone = None
        self.tip = None
        self.split_thread = SplitThread()
        # Prediction model
        # self.prediction_path = Path(
        #     "ConeI_Data/models/b7_knn_artifact.joblib"
        # )

    def has_frame(self):
        with self.frame_lock:
            return self.latest_frame is not None

    def get_latest_frame(self):
        with self.frame_lock:
            if self.latest_frame is None:
                return None

            return self.latest_frame.copy()

    def _capture_frame(self):
        # frame = self._cam.capture_raw_image()

        # TEMPORARY TEST IMAGE:
        # Uncomment only for static image testing.
        frame = cv2.imread("tip_image_20260106_120856_602.bmp")

        if frame is None:
            return None

        return frame

    def _process_prediction(self, frame, trigger_type):
        try:
            self.cone, self.tip = self.split_thread.split_thread_tip(frame)

            if self.cone is None or self.tip is None:
                raise ValueError("Cone or tip image is empty.")

            cone_data = encode_jpg(self.cone)
            tip_data = encode_jpg(self.tip)

            if cone_data and tip_data:
                self.cone_tip.emit(j({
                    "cone": cone_data,
                    "tip": tip_data
                }))

            result = "GOOD"
            if tip_data:
                try:
                    from classes.compare_tips import compare_tips
                    result, value = compare_tips(self.tip)
                    
                    if result == "BAD":
                        self.prediction_finished.emit(j({
                                "ok": True,
                                "trigger": "tip",
                                "result": result,
                                "value": str(value)
                            }))
                except (OSError, ValueError, RuntimeError) as exc:
                    error_log("Save captured tip image", exc)
            if result == "GOOD":
                jobid = read_jobid()

                if trigger_type == "white":
                    position = "top_white"
                    threshold = read_top_white_threshold()
                elif trigger_type == "uv":
                    position = "top_uv"
                    threshold = read_top_uv_threshold()
                else:
                    position = "top_white"
                    threshold = read_top_white_threshold()

                result, value = prediction_process(
                    jobid,
                    threshold,
                    self.cone,position=position
                )

                self.prediction_finished.emit(j({
                    "ok": True,
                    "trigger": trigger_type,
                    "result": result,
                    "value": str(value)
                }))

        except Exception as e:

            error_log("Prediction processing", e)

            self.prediction_finished.emit(j({
                "ok": False,
                "trigger": trigger_type,
                "result": "ERROR",
                "message": str(e)
            }))

    
    def _get_fresh_frame(self, trigger_type):

        try:
            exposure = float(
                read_setup_setting(f"{trigger_type}_exposure")
            )

            # Exposure settings are in microseconds.
            # Wait at least 100 ms, or exposure time + 50 ms.
            wait_ms = max(100, int(exposure / 1000) + 50)

            print(
                f"[CAMERA] Waiting {wait_ms} ms for "
                f"{trigger_type.upper()} exposure..."
            )

            QThread.msleep(wait_ms)

            # Flush old buffered frames.
            for i in range(5):

                old_frame = self._capture_frame()

                if old_frame is None:
                    error_log(
                        "Camera Buffer",
                        f"Unable to flush frame {i + 1}"
                    )
                    return None

            # This is the fresh frame after buffer flushing.
            fresh_frame = self._capture_frame()

            if fresh_frame is None:
                return None

            print(
                f"[CAMERA] Fresh {trigger_type.upper()} frame captured"
            )

            return fresh_frame

        except Exception as e:

            error_log("Fresh Frame Capture", e)
            return None


    @pyqtSlot()
    def start(self):

        if self._running:
            return

        self._running = True

        try:
            self._cam = self._cam_factory()

            if self._cam is None:
                self.open_failed = True
                self.status.emit("Camera open failed")
                return

            self.status.emit(f"{self.mode} camera started")

            while self._running:

                try:
                    trigger_type = None

                    # Get triggered capture request
                    if self.mode in ("prediction", "training"):
                        try:
                            trigger_type = self.prediction_requests.get_nowait()
                        except Empty:
                            pass

                    # Switch exposure before capturing
                    if trigger_type is not None:
                        # Apply White / UV exposure first.
                        exposure_ok = self._set_trigger_exposure(trigger_type)

                        if not exposure_ok:

                            if self.mode == "prediction":
                                self.prediction_finished.emit(j({
                                    "ok": False,
                                    "trigger": trigger_type,
                                    "result": "ERROR",
                                    "message": f"Unable to set {trigger_type} exposure."
                                }))

                            elif self.mode == "training":
                                self.training_capture_signal.emit(
                                    trigger_type, None
                                )

                            continue

                        # Wait for the new exposure and get a fresh frame.
                        frame = self._get_fresh_frame(trigger_type)

                    else:

                        # Normal live preview.
                        frame = self._capture_frame()


                    if frame is None:
                        QThread.msleep(10)
                        continue

                    with self.frame_lock:
                        first_frame = self.latest_frame is None
                        self.latest_frame = frame.copy()

                    # Preview
                    if self.mode == "live" or first_frame or trigger_type is not None:

                        base64_data = encode_jpg(frame)

                        if base64_data:
                            self.frame_signal.emit(base64_data)

                    # ---------------- TRAINING ----------------
                    if self.mode == "training" and trigger_type is not None:

                        self.training_capture_signal.emit(
                            trigger_type,
                            frame.copy()
                        )

                    # ---------------- PREDICTION ----------------
                    elif self.mode == "prediction" and trigger_type is not None:

                        self._process_prediction(frame, trigger_type)

                except Exception as e:

                    self.status.emit(f"Grab error: {e}")
                    error_log("CameraGrabWorker", e)

                    QThread.msleep(50)

                QThread.msleep(5)

        except Exception as e:

            error_log("Camera Worker", e)
            self.status.emit(f"Camera error: {e}")

        finally:

            self._running = False

            try:
                if self._cam:
                    self._cam.close()
            except Exception as e:
                error_log("Camera Close", e)

            self._cam = None

            self.status.emit("Camera grabbing stopped")

    def _set_trigger_exposure(self, trigger_type):

        if trigger_type not in ("white", "uv"):
            return False

        try:

            setting_key = f"{trigger_type}_exposure"

            exposure = read_setup_setting(setting_key)

            if exposure is None or str(exposure).strip() == "":
                raise ValueError(f"{setting_key} is not configured.")

            exposure = float(exposure)

            if not math.isfinite(exposure) or exposure <= 0:
                raise ValueError(f"Invalid exposure: {exposure}")

            if self._cam is None:
                raise RuntimeError("Camera is not initialized.")

            change_method = getattr(
                self._cam,
                "change_exposure",
                None
            )

            if not callable(change_method):
                raise RuntimeError(
                    f"{type(self._cam).__name__} does not support exposure changes."
                )

            # Both LucidCamera and Webcam should implement:
            # change_exposure(exposure, save=False)
            success = change_method(exposure, save=False)

            if not success:
                raise RuntimeError(
                    f"Unable to apply {trigger_type} exposure: {exposure}"
                )

            get_method = getattr(self._cam, "get_exposure", None)

            if callable(get_method):

                actual = get_method()

                print(
                    f"[{type(self._cam).__name__}] "
                    f"{trigger_type.upper()} requested={exposure}, "
                    f"actual={actual}"
                )

            print(f"{trigger_type.upper()} exposure applied successfully.")

            return True

        except Exception as e:

            error_log(
                f"Set {trigger_type} Exposure",
                e
            )

            self.status.emit(
                f"{trigger_type.upper()} exposure failed: {e}"
            )

            return False


    @pyqtSlot()
    def stop(self):
        self._running = False


# ================= BRIDGE CLASS =================
class Bridge(QObject):
    frame_signal = pyqtSignal(str)  # Base64 JPEG string
    cone_tip = pyqtSignal(str)
    model_training_status = pyqtSignal(str)
    prediction_status = pyqtSignal(str)

    def __init__(self, main_window, settings):
        super().__init__()
        self.main_window = main_window
        self.web_view = main_window.view
        self.qt_settings = settings
        self.cam_thread = None
        self.cam_worker = None
        self.live_start = False
        self.training_start = False
        self.prediction_start = False
        self.latest_frame = None
        self.white_light_process = False
        self.uv_light_process = False
        self.active_job_id = ""
        self.session_white_count = 0
        self.session_uv_count = 0
        self.prediction_message = ""
        self.training_phase = "camera"
        self.job_id = None
        self.model_training_process = None

        self.timer = QTimer(self)
        self.timer.timeout.connect(self.connection_check)

    
    def connection_check(self):
        try:
            if self.training_start:
                self._poll_training_capture()
            elif self.prediction_start:
                self._poll_prediction_capture()
        except Exception as exc:
            if self.training_start:
                self.training_phase = "capture_error"
            elif self.prediction_start:
                self._set_prediction_status("Unable to check PLC inspection requests.")
            error_log("PLC Connection Check", exc)

    def _set_prediction_status(self, message):
        if message != self.prediction_message:
            self.prediction_message = message
            self.prediction_status.emit(message)

    def _poll_prediction_capture(self):
        if self.cam_worker.open_failed:
            self._set_prediction_status("Camera could not open. Check the camera connection and settings.")
            return

        white = white_light_signal()
        uv = uv_light_signal()

        if white is not None:
            if white == 1 and not self.white_light_process:
                self.cam_worker.prediction_requests.put("white")
            self.white_light_process = white == 1

        if uv is not None:
            if uv == 1 and not self.uv_light_process:
                self.cam_worker.prediction_requests.put("uv")
            self.uv_light_process = uv == 1

        if white is None or uv is None:
            self._set_prediction_status("Unable to read the PLC inspection signals.")
        elif not self.cam_worker.has_frame():
            self._set_prediction_status("Waiting for a camera frame...")
        else:
            self._set_prediction_status("Waiting for a White Light or UV signal...")

    def _poll_training_capture(self):
        if self.cam_worker.open_failed:
            self.training_phase = "camera_error"
            return

        white = white_light_signal()
        uv = uv_light_signal()

        if white is None or uv is None:
            self.training_phase = "plc_error"
            return

        self.training_phase = "waiting"

        # Reset trigger states when PLC signal becomes OFF
        if white != 1:
            self.white_light_process = False

        if uv != 1:
            self.uv_light_process = False

        # WHITE trigger
        if white == 1 and not self.white_light_process:

            self.white_light_process = True

            self.cam_worker.prediction_requests.put("white")

            self.training_phase = "white_capture"
            return

        # UV trigger
        if uv == 1 and not self.uv_light_process:

            self.uv_light_process = True

            self.cam_worker.prediction_requests.put("uv")

            self.training_phase = "uv_capture"
            return

    @pyqtSlot(str, object)
    def handle_training_capture(self, trigger_type, frame):

        try:

            if frame is None:
                self.training_phase = "capture_error"

                if trigger_type == "white":
                    white_light_result(2)

                elif trigger_type == "uv":
                    uv_light_result(2)

                error_log(
                    "Training Capture",
                    f"{trigger_type} exposure or image capture failed"
                )

                return

            if trigger_type == "white":

                position = "top_white"
                sequence = self.session_white_count + 1

            elif trigger_type == "uv":

                position = "top_uv"
                sequence = self.session_uv_count + 1

            else:
                return

            # Save original captured frame
            success = self.save_training_images(
                frame,
                self.job_id,
                position,
                sequence
            )

            if not success:

                self.training_phase = "capture_error"

                if trigger_type == "white":
                    white_light_result(2)

                else:
                    uv_light_result(2)

                return

            # Update counters
            if trigger_type == "white":

                self.session_white_count += 1
                self._show_training_frame(frame)
                white_light_result(1)

            elif trigger_type == "uv":

                self.session_uv_count += 1
                self._show_training_frame(frame)
                uv_light_result(1)

            self.training_phase = "waiting"

        except Exception as e:

            error_log("Training Capture Handler", e)
            self.training_phase = "capture_error"

            if trigger_type == "white":
                white_light_result(2)

            elif trigger_type == "uv":
                uv_light_result(2)
                
    @pyqtSlot(str)
    def handle_prediction_result(self, data):

        try:
            result_data = json.loads(data)

            trigger_type = result_data.get("trigger")
            result = result_data.get("result")
            ok = result_data.get("ok", False)

            print("Prediction Result:", result_data)

            # ---------------- ERROR HANDLING ----------------
            if not ok or result == "ERROR":

                error_log(
                    "Prediction Result",
                    result_data.get("message", "Prediction failed")
                )

                if trigger_type == "white":
                    white_light_result(2)

                elif trigger_type == "uv":
                    uv_light_result(2)

                return

            # ---------------- WHITE PREDICTION ----------------
            if trigger_type == "white" or trigger_type == "tip":

                if result == "BAD":
                    white_light_result(2)

                elif result == "GOOD":
                    white_light_result(1)

                else:
                    white_light_result(2)

            # ---------------- UV PREDICTION ----------------
            elif trigger_type == "uv":

                if result == "BAD":
                    uv_light_result(2)

                elif result == "GOOD":
                    uv_light_result(1)

                else:
                    uv_light_result(2)

            else:
                error_log(
                    "Prediction Result Handler",
                    f"Unknown trigger type: {trigger_type}"
                )

        except Exception as e:
            error_log("Prediction Result Handler", e)


    def _show_training_frame(self, frame):
        try:
            data = encode_jpg(frame)
            if data:
                self.frame_signal.emit(data)
        except Exception as exc:
            error_log("Training preview", exc)

    def save_training_images(self, image, job_id, position, sequence):
        if image is None or image.size == 0:
            return False
        folder = TRAINING_IMG / job_id / position
        folder.mkdir(parents=True, exist_ok=True)
        filename = f"{self.capture_session_id}_{sequence:06d}.bmp"
        success, buffer = cv2.imencode(".bmp", image)
        if not success:
            return False
        (folder / filename).write_bytes(buffer.tobytes())
        return True


    @pyqtSlot(result=str)
    def training_job_options(self):
        try:
            jobs = sorted(
                folder.name for folder in TRAINING_IMG.iterdir()
                if folder.is_dir()
            )
        except FileNotFoundError:
            return j([])
        except OSError as exc:
            error_log("Training job folders", exc)
            return j([])

        return j([{"job_id": job} for job in jobs])

    def _saved_training_job(self, job_id):
        root = TRAINING_IMG.resolve()
        job = root / job_id
        if job.parent != root or job.resolve() != job or not job.is_dir():
            raise ValueError("The selected training job folder could not be found.")
        return job

    @pyqtSlot(str, result=str)
    def getTrainingJobFolders(self, job_id):
        try:
            job = self._saved_training_job(job_id)
            parts = job.name.rsplit("_", 2)
            material, count = parts[1:] if len(parts) == 3 else ("", "")
            return j({"ok": True, "material": material, "count": count})
        except (OSError, ValueError, RuntimeError) as exc:
            return j({"ok": False, "message": str(exc)})

    def _training_images(self, job):
        light_by_folder = {
            "top_white": "white", "white_field_white": "white",
            "top_uv": "uv", "uv_light_uv": "uv",
        }
        for folder in sorted(job.iterdir()):
            light = light_by_folder.get(folder.name.lower())
            if not light or not folder.is_dir() or folder.resolve() != folder:
                continue
            for image in sorted(folder.iterdir()):
                if image.suffix.lower() in {".bmp", ".jpg", ".jpeg", ".png", ".webp"}:
                    if image.is_file() and image.resolve() == image:
                        yield image, light

    def _training_job_totals(self, job_id):
        counts = {"white": 0, "uv": 0}
        if job_id:
            try:
                job = self._saved_training_job(job_id)
            except ValueError:
                return counts
            for _, light in self._training_images(job):
                counts[light] += 1
        return counts

    @pyqtSlot(str, result=str)
    def getTrainingCaptureStatus(self, job_id):
        job_id = job_id or self.active_job_id
        capturing = self.training_start and job_id == self.active_job_id
        try:
            return j({
                "ok": True,
                "job_id": job_id,
                "stage": "capturing" if capturing else "idle",
                "phase": self.training_phase if capturing else "",
                "job_totals": self._training_job_totals(job_id),
            })
        except (OSError, RuntimeError) as exc:
            error_log("Training image counts", exc)
            return j({"ok": False})

    @pyqtSlot(str, result=str)
    def getTrainingImageItems(self, job_id):
        try:
            if job_id == self.active_job_id and not (TRAINING_IMG / job_id).exists():
                return j({"ok": True, "items": []})
            job = self._saved_training_job(job_id)
            items = [
                {
                    "filename": image.relative_to(job).as_posix(),
                    "light": light,
                    "url": QUrl.fromLocalFile(str(image)).toString(),
                }
                for image, light in self._training_images(job)
            ]
            return j({"ok": True, "items": items})
        except (OSError, ValueError, RuntimeError) as exc:
            error_log("Training job images", exc)
            return j({"ok": False, "items": []})

    @pyqtSlot(str, str, result=str)
    def deleteTrainingImage(self, job_id, filename):
        try:
            job = self._saved_training_job(job_id)
            for image, _ in self._training_images(job):
                if image.relative_to(job).as_posix() == filename:
                    image.unlink()
                    return j({"ok": True, "message": "Image deleted."})
            return j({"ok": False, "message": "The selected image was not found."})
        except (OSError, ValueError, RuntimeError) as exc:
            error_log("Delete training image", exc)
            return j({"ok": False, "message": "Unable to delete the selected image."})

    @pyqtSlot(result=str)
    def startCamera(self):

        if self.cam_thread and self.cam_thread.isRunning():
            return "already_running"

        self.cam_thread = QThread()

        self.cam_worker = CameraGrabWorker(
            self._create_and_open_camera_for_worker,
             mode="live"
        )

        self.cam_worker.moveToThread(self.cam_thread)

        # Worker frame -> Bridge frame
        self.cam_worker.frame_signal.connect(
            self.frame_signal.emit
        )

        self.cam_thread.started.connect(
            self.cam_worker.start
        )

        self.cam_thread.start()

        self.live_start = True

        return "ok"


    @pyqtSlot(result=str)
    def stopCamera(self):
        if self.cam_worker:
            self.cam_worker.stop()

        if self.cam_thread:
            self.cam_thread.quit()
            if not self.cam_thread.wait(5000):
                return "Camera is still stopping."

        self.cam_worker = None
        self.cam_thread = None
        self.live_start = False
        return "ok"


    @pyqtSlot(str, bool, str, str, result=str)
    def startTraining(self, job, select, material, count):

        try:
            if select:
                job_id = job
            else:
                job_id = f"{job}_{material}_{count}"

            if not job_id or Path(job_id).name != job_id or job_id in {".", ".."}:
                return j({"ok": False, "message": "Choose a valid training job folder name."})

            if select:
                self._saved_training_job(job_id)

            if not ensure_connected():
                return j({
                    "ok": False,
                    "message": "PLC Not Connected."
                })


            if self.cam_thread and self.cam_thread.isRunning():
                return j({
                    "ok": False,
                    "message": "Camera is already running."
                })

            self.job_id = job_id
            self.active_job_id = job_id
            self.capture_session_id = time.time_ns()
            self.session_tip_count = 0
            self.session_white_count = 0
            self.session_uv_count = 0
            self.training_phase = "camera"
            self.white_light_process = False
            self.uv_light_process = False

            self.cam_thread = QThread()

            self.cam_worker = CameraGrabWorker(
                self._create_and_open_camera_for_worker,
                mode="training"
            )

            self.cam_worker.moveToThread(self.cam_thread)

            self.cam_worker.frame_signal.connect(self.frame_signal.emit)

            self.cam_worker.training_capture_signal.connect(
                self.handle_training_capture
            )

            self.cam_thread.started.connect(
                self.cam_worker.start
            )

            self.training_start = True

            if not self.timer.isActive():
                self.timer.start(20)

            self.cam_thread.start()

            return j({
                "ok": True,
                "stage": "capturing",
                "phase": self.training_phase,
                "job_id": self.active_job_id,
                "job_totals": self._training_job_totals(self.active_job_id),
                "message": "Waiting for PLC trigger."
            })

        except Exception as e:

            self.training_start = False

            error_log("Start Training", e)

            return j({
                "ok": False,
                "message": str(e)
            })

    @pyqtSlot(result=str)
    def stopTraining(self):

        try:
            self.training_start = False

            if self.timer.isActive():
                self.timer.stop()

            if self.cam_worker:
                self.cam_worker.stop()

            if self.cam_thread:
                self.cam_thread.quit()

                # Wait for camera worker to finish
                stopped = self.cam_thread.wait(5000)

                if not stopped:
                    return j({
                        "ok": False,
                        "stage": "stopping",
                        "message": "Camera is still stopping. Check camera capture timeout."
                    })

            self.cam_worker = None
            self.cam_thread = None

            self.live_start = False

            return j({
                "ok": True,
                "stage": "completed",
                "phase": "closing",
                "job_id": self.active_job_id,
                "job_totals": self._training_job_totals(self.active_job_id),
                "message": "Training capture stopped successfully."
            })

        except Exception as e:

            error_log("Stop Training", e)

            return j({
                "ok": False,
                "stage": "failed",
                "message": str(e)
            })

    
    @pyqtSlot(str, result=str)
    def startModelTraining(self, jobid):
        if self.model_training_process is not None:
            return j({"ok": False, "message": "Model training is already running."})

        try:
            job = self._saved_training_job(jobid)
        except (OSError, ValueError, RuntimeError) as exc:
            return j({"ok": False, "message": str(exc)})

        process = QProcess(self)
        self.model_training_process = process
        self.model_training_job = jobid
        self.model_training_result = {}
        process.setProcessChannelMode(QProcess.ForwardedErrorChannel)
        process.readyReadStandardOutput.connect(self._read_model_training)
        process.finished.connect(self._finish_model_training)
        process.errorOccurred.connect(self._model_training_process_error)
        args = [] if getattr(sys, "frozen", False) else [str(APP_DIR / "app.py")]
        process.start(sys.executable, [
            *args, "--train-models", str(job), str(MODELS_DIR / job.name)
        ])
        return j({"ok": True})

    @pyqtSlot(result=str)
    def startPrediction(self):

        try:

            if not ensure_connected():
                return j({
                    "ok": False,
                    "message": "PLC Not Connected"
                })

            job_id = read_jobid()

            if not job_id:
                return j({
                    "ok": False,
                    "message": "Job Id Not Selected"
                })

            self.job_id = job_id

            if self.cam_thread and self.cam_thread.isRunning():
                return j({
                    "ok": False,
                    "message": "Camera is already running."
                })


            self.white_light_process = False
            self.uv_light_process = False

            self.cam_thread = QThread()
            
            self.cam_worker = CameraGrabWorker(
                self._create_and_open_camera_for_worker,
                mode="prediction"
            )

            self.cam_worker.moveToThread(self.cam_thread)

            self.cam_worker.frame_signal.connect(
                self.frame_signal.emit
            )

            self.cam_worker.cone_tip.connect(
                self.cone_tip.emit
            )

            # NEW: Prediction result -> Bridge
            self.cam_worker.prediction_finished.connect(
                self.handle_prediction_result
            )

            self.cam_thread.started.connect(
                self.cam_worker.start
            )

            self.prediction_message = ""
            self.prediction_start = True
            self.training_start = False

            if not self.timer.isActive():
                self.timer.start(20)

            self.cam_thread.start()

            return j({
                "ok": True,
                "stage": "capturing",
                "phase": "waiting",
                "message": "Waiting for a camera frame..."
            })

        except Exception as e:

            self.prediction_start = False

            error_log("Start Prediction", e)

            return j({
                "ok": False,
                "message": str(e)
            })
        

    @pyqtSlot(result=str)
    def stopPrediction(self):

        try:

            self.prediction_start = False

            self.white_light_process = False
            self.uv_light_process = False

            if self.timer.isActive():
                self.timer.stop()

            if self.cam_worker:
                self.cam_worker.stop()

            if self.cam_thread:

                self.cam_thread.quit()

                stopped = self.cam_thread.wait(5000)

                if not stopped:
                    return j({
                        "ok": False,
                        "stage": "stopping",
                        "message": "Camera is still stopping."
                    })

            self.cam_worker = None
            self.cam_thread = None

            self.live_start = False

            return j({
                "ok": True,
                "stage": "completed",
                "phase": "closing",
                "message": "Prediction stopped successfully."
            })

        except Exception as e:

            error_log("Stop Prediction", e)

            return j({
                "ok": False,
                "stage": "failed",
                "message": str(e)
            })


    def _read_model_training(self):
        process = self.model_training_process
        while process.canReadLine():
            line = bytes(process.readLine())
            try:
                update = json.loads(line)
            except (UnicodeError, ValueError):
                continue
            self.model_training_result = update
            if update["stage"] == "running":
                self.model_training_status.emit(j({
                    **update, "job_id": self.model_training_job
                }))

    def _model_training_process_error(self, error):
        if error == QProcess.FailedToStart:
            self._finish_model_training(-1, QProcess.CrashExit)

    def _finish_model_training(self, exit_code, exit_status):
        process = self.model_training_process
        self._read_model_training()
        result = self.model_training_result
        if result.get("stage") != "failed" and (
            exit_status != QProcess.NormalExit
            or exit_code != 0
            or result.get("stage") != "completed"
        ):
            result = {
                **result,
                "stage": "failed",
                "message": f"Training process stopped ({exit_code}). {process.errorString()}",
            }
        self.model_training_process = None
        process.deleteLater()
        self.model_training_status.emit(j({
            **result, "job_id": self.model_training_job
        }))


    def _new_camera_instance(self):
        """
        Always create a fresh camera object.
        Do not reuse self.cam after _release_camera(), because self.cam may be None.
        """
        try:
            self.settings = self.load_settings_json(SETTINGS_JSON)
            camera_name = str(self.settings.get("camera_name", "lucid")).strip().lower()

            if camera_name == "lucid":
                from classes.lucid import LucidCamera
                return LucidCamera()

            elif camera_name == "hikrobot":
                from classes.hikrobot import HikRobotCamera
                return HikRobotCamera()

            elif camera_name == "webcam":
                idx = int(self.settings.get("camera_index", 0))
                return Webcam(index=idx)

            else:
                print(f"⚠️ Unknown camera_name in settings.json: {camera_name}")
                return None

        except Exception as e:
            error_log("New_camera_instance error",e)
            return None

    def _create_and_open_camera_for_worker(self):
        """
        This is called inside worker thread.
        Do not use self.web_view here.
        Do not use old self.cam here.
        """
        try:
            saved_exposure = read_setup_setting("white_exposure")
        except (ValueError, OSError) as exc:
            error_log("Read camera exposure", exc)
            return None
        exposure = None if saved_exposure == "" else saved_exposure
        

        try:
            cam = self._new_camera_instance()

            if cam is not None:
                try:
                    if cam.open(exposure):
                        return cam
                except Exception as exc:
                    error_log("Open camera", exc)

                cam.close()

        except Exception as e:
            error_log("Error",e)
            

        # Fallback webcam
        try:
            idx = self.settings.get("camera_index", 0)
            cam = Webcam(index=int(idx))
            ok = cam.open(exposure)
            print(f"⚠️ Worker: Webcam.open({idx}) = {ok}")
            if ok:
                return cam
        except Exception as e:
            error_log("Webcam fallback error",e)


        return None


    def load_settings_json(self, path: Path) -> dict:
        path.parent.mkdir(parents=True, exist_ok=True)

        if not path.exists():
            data = {}
            path.write_text(json.dumps(data, indent=2))
            return data

        try:
            return json.loads(path.read_text())
        except Exception as e:
            error_log("Bridge load setting",e)
            # corrupted JSON fallback
            return {}
     
        
    @pyqtSlot()
    def showTraining(self):
        self.main_window.load_page(TRAINING_PAGE)
        
    @pyqtSlot()
    def showController(self):
        self.main_window.load_page(CONTROLLER_PAGE)
        
    @pyqtSlot()
    def showReport(self):
        self.main_window.open_report_window()

    @pyqtSlot()
    def showHome(self):
        self.main_window.load_page(INDEX_PAGE)

    @pyqtSlot(result=str)
    def getStorageStatus(self):
        try:
            usage = shutil.disk_usage(RUN_DIR)
            return j({
                "total": usage.total,
                "used": usage.used,
                "free": usage.free,
                "used_percent": 100 * usage.used / usage.total if usage.total else 0,
            })
        except OSError as exc:
            error_log("Read storage status", exc)
            return j({"error": "Storage status unavailable"})

    @pyqtSlot(result=str)
    def get_top_white_threshold(self):
        try:
            return j({"value": read_top_white_threshold()})
        except (ValueError, TypeError, OSError) as exc:
            error_log("Read top threshold", exc)
            return j({"message": "Could not read the top threshold."})

    @pyqtSlot(str, result=str)
    def set_top_white_threshold(self, value):
        try:
            return j({"value": write_top_white_threshold(value)})
        except ValueError as exc:
            return j({"message": str(exc)})
        except (TypeError, OSError) as exc:
            error_log("Save top threshold", exc)
            return j({"message": "Could not save the top threshold."})

    @pyqtSlot(result=str)
    def get_top_uv_threshold(self):
        try:
            return j({"value": read_top_uv_threshold()})
        except (ValueError, TypeError, OSError) as exc:
            error_log("Read top threshold", exc)
            return j({"message": "Could not read the top threshold."})

    @pyqtSlot(str, result=str)
    def set_top_uv_threshold(self, value):
        try:
            return j({"value": write_top_uv_threshold(value)})
        except ValueError as exc:
            return j({"message": str(exc)})
        except (TypeError, OSError) as exc:
            error_log("Save top threshold", exc)
            return j({"message": "Could not save the top threshold."})

    @pyqtSlot(result=str)
    def get_tip_threshold(self):
        try:
            return j({"value": read_tip_threshold()})
        except (ValueError, TypeError, OSError) as exc:
            error_log("Read tip threshold", exc)
            return j({"message": "Could not read the tip threshold."})

    @pyqtSlot(str, result=str)
    def set_tip_threshold(self, value):
        try:
            return j({"value": write_tip_threshold(value)})
        except ValueError as exc:
            return j({"message": str(exc)})
        except (TypeError, OSError) as exc:
            error_log("Save tip threshold", exc)
            return j({"message": "Could not save the tip threshold."})

    @pyqtSlot(str, result=str)
    def get_setup_setting(self, key):
        try:
            data = {"value": read_setup_setting(key)}
            if key == "white_exposure" or key in LIGHT_EXPOSURE_KEYS:
                data["limits"] = read_exposure_limits()
            return j(data)
        except (ValueError, OSError) as exc:
            error_log("Read setup setting", exc)
            return j({"message": "Could not read this setting."})

    @pyqtSlot(str, str, result=str)
    def set_setup_setting(self, key, value):
        try:
            return j({"value": write_setup_setting(key, value)})
        except ValueError as exc:
            return j({"message": str(exc)})
        except OSError as exc:
            error_log("Save setup setting", exc)
            return j({"message": "Could not save this setting."})

    @pyqtSlot(result=str)
    def shift_list(self):
        try:
            return j(list_shifts())
        except sqlite3.Error as exc:
            error_log("List shifts", exc)
            return j({"message": "Could not load shifts."})

    @pyqtSlot(str, str, str, result=str)
    def shift_add(self, name, start, end):
        try:
            add_shift(name, start, end)
            return "OK"
        except ValueError as exc:
            return str(exc)
        except sqlite3.Error as exc:
            error_log("Add shift", exc)
            return "Could not add the shift."

    @pyqtSlot(str, result=str)
    def shift_delete(self, shift_id):
        try:
            remove_shift(shift_id)
            return "OK"
        except ValueError as exc:
            return str(exc)
        except sqlite3.Error as exc:
            error_log("Remove shift", exc)
            return "Could not remove the shift."

    @pyqtSlot(result=str)
    def get_tip_images(self):
        try:
            images = list_tip_images()
            selected = read_tip_selection()
            return j({
                "items": [
                    {"name": image.name, "url": QUrl.fromLocalFile(str(image)).toString()}
                    for image in images
                ],
                "selected": [image.name for image in images if image.name in selected],
            })
        except (OSError, ValueError, RuntimeError) as exc:
            error_log("List tip images", exc)
            return j({"message": "Could not load tip images."})

    @pyqtSlot(str, result=str)
    def save_tip_image_selection(self, payload):
        try:
            names = json.loads(payload)
            if not isinstance(names, list) or len(names) > 100:
                return j({"message": "Select one tip image to save."})
            if names and not any(image.name == names[0] for image in list_tip_images()):
                return j({"message": "The selected tip image is no longer available."})
            write_tip_selection(names)
            return j({"selected": names})
        except (OSError, ValueError, RuntimeError) as exc:
            error_log("Save tip selection", exc)
            return j({"message": "Could not save the tip image selection."})

    @pyqtSlot(str, result=str)
    def delete_good_images(self, payload):
        try:
            names = json.loads(payload)
            if not isinstance(names, list):
                raise ValueError("Expected a list of tip image names.")
            deleted = []
            for image in list_tip_images():
                if image.name in names:
                    image.unlink()
                    deleted.append(image.name)
            saved = read_tip_selection()
            remaining = [name for name in saved if name not in deleted]
            if remaining != saved:
                write_tip_selection(remaining)
            return j({"deleted": deleted})
        except (OSError, ValueError, RuntimeError) as exc:
            error_log("Delete tip images", exc)
            return j({"message": "Could not delete the selected tip images."})

    @pyqtSlot()
    def showSetting(self):
        self.main_window.load_page(SETTINGS_PAGE)

    @pyqtSlot(result=str)
    def openInvoiceViewer(self):
        try:
            from classes.invoice_viewer import InvoiceViewer

            parent = getattr(self.main_window, "report_window", None) or self.main_window
            viewer = InvoiceViewer(parent)
            viewer.finished.connect(viewer.deleteLater)
            viewer.open()
            return ""
        except Exception as exc:
            error_log("Open invoice viewer", exc)
            return "Could not open invoice preview"
