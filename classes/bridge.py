import json
import sqlite3
import sys
from pathlib import Path
from PyQt5.QtCore import QObject, pyqtSlot, pyqtSignal, QThread, QTimer, QUrl, QProcess
import time
import threading
import cv2
import base64
from classes.split_thread import split_thread_tip
from classes.shifts import add_shift, list_shifts, remove_shift
from classes.PreB7 import prediction_process
from classes.tip_images import TIP_FOLDER_NAME, list_tip_images, save_tip_image
from classes.top_threshold import (
    read_tip_selection, write_tip_selection,
    read_setup_setting, read_tip_threshold, read_top_threshold,
    write_setup_setting, write_tip_threshold, write_top_threshold,
)
# from classes.plc import plc_check, white_light_signal, uv_light_signal
from classes.Plc_connection import machine_status, uv_light_signal, white_light_signal, uv_light_result, white_light_result, ensure_connected
# Project Imports
from paths import (
    APP_DIR, TRAINING_PAGE , CONTROLLER_PAGE, INDEX_PAGE, SETTINGS_PAGE, SETTINGS_JSON, TRAINING_IMG, MODELS_DIR
)


# ✅ CHANGED: Import HikRobotCamera instead of BaslerCamera
from classes.webcam import Webcam
from classes.logging import error_log


def j(d):
    try:
        return json.dumps(d, separators=(",", ":"))
    except Exception as e:
        error_log("J()",e)
        return json.dumps({"ok": False, "message": f"JSON error: {e}"})




class CameraGrabWorker(QObject):
    frame_signal = pyqtSignal(str)
    cone_tip = pyqtSignal(str)
    status = pyqtSignal(str)

    # Sends prediction result to Bridge
    prediction_finished = pyqtSignal(str)

    def __init__(self, cam_factory_func, view=None,
                 mode="live", trigger_event=None):
        super().__init__()

        self._cam_factory = cam_factory_func
        self._running = False
        self._cam = None
        self.view = view

        self.mode = mode
        self.trigger_event = trigger_event

        self.latest_frame = None
        self.frame_lock = threading.Lock()

        self._previous_trigger = False

        self.cone = None
        self.tip = None

        # Prediction trigger type: white or uv
        self.trigger_type = "white"

        # Prediction model
        self.prediction_path = Path(
            "ConeI_Data/models/b7_knn_artifact.joblib"
        )

    def get_latest_frame(self):
        with self.frame_lock:
            if self.latest_frame is None:
                return None

            return self.latest_frame.copy()

    def _encode_jpg(self, image):
        if image is None:
            return None

        success, buffer = cv2.imencode(".jpg", image)

        if not success:
            return None

        return base64.b64encode(
            buffer.tobytes()
        ).decode("utf-8")

    def _capture_frame(self):
        frame = self._cam.capture_raw_image()

        # TEMPORARY TEST IMAGE:
        # Uncomment only for static image testing.
        # frame = cv2.imread("tip_image_20260106_120856_602.bmp")

        if frame is None:
            return None

        return frame

    def _process_prediction(self, frame, trigger_type):
        try:
            self.cone, self.tip = split_thread_tip(frame)

            if self.cone is None or self.tip is None:
                raise ValueError("Cone or tip image is empty.")

            cone_data = self._encode_jpg(self.cone)
            tip_data = self._encode_jpg(self.tip)

            if cone_data and tip_data:
                self.cone_tip.emit(j({
                    "cone": cone_data,
                    "tip": tip_data
                }))

            if tip_data:
                try:
                    save_tip_image(base64.b64decode(tip_data))
                except (OSError, ValueError, RuntimeError) as exc:
                    error_log("Save captured tip image", exc)

            result, value = prediction_process(
                self.prediction_path,
                read_top_threshold(),
                self.cone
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

    @pyqtSlot()
    def start(self):

        if self._running:
            return

        self._running = True

        try:

            self._cam = self._cam_factory()

            if self._cam is None:
                self.status.emit("Camera open failed")
                return

            self.status.emit(f"{self.mode} camera started")

            while self._running:

                try:

                    frame = self._capture_frame()

                    if frame is None:
                        QThread.msleep(5)
                        continue

                    with self.frame_lock:
                        self.latest_frame = frame.copy()

                    should_process = False

                    if self.mode == "live":
                        should_process = True

                    elif self.mode in ("training", "prediction"):

                        trigger = (
                            self.trigger_event.is_set()
                            if self.trigger_event
                            else False
                        )

                        # Process only on rising edge
                        if trigger and not self._previous_trigger:
                            should_process = True

                        self._previous_trigger = trigger

                    if not should_process:
                        QThread.msleep(5)
                        continue

                    base64_data = self._encode_jpg(frame)

                    if base64_data:
                        self.frame_signal.emit(base64_data)

                    # ---------------- PREDICTION ----------------
                    if self.mode == "prediction":

                        trigger_type = self.trigger_type

                        self._process_prediction(
                            frame.copy(),
                            trigger_type
                        )

                    # ---------------- TRAINING ----------------
                    # Training frame is displayed only.
                    # Bridge saves the triggered frame.
                    # This keeps your existing training logic intact.

                except Exception as e:

                    self.status.emit(f"Grab error: {e}")
                    error_log("CameraGrabWorker", e)

                    QThread.msleep(50)

                QThread.msleep(10)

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

    @pyqtSlot()
    def stop(self):
        self._running = False


# ================= BRIDGE CLASS =================
class Bridge(QObject):
    frame_signal = pyqtSignal(str)  # Base64 JPEG string
    cone_tip = pyqtSignal(str)
    model_training_status = pyqtSignal(str)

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
        self.plc_status = False
        self.white_light_signal = False
        self.white_light_process = False
        self.uv_light_signal = False
        self.uv_light_process = False
        self.training_trigger = threading.Event()
        self.prediction_tigger = threading.Event()
        self.active_job_id = ""
        self.session_white_count = 0
        self.session_uv_count = 0
        self.job_id = None
        self.model_training_process = None

        self.timer = QTimer(self)
        self.timer.timeout.connect(self.connection_check)

    
    def connection_check(self):
        try:
            self.plc_status = machine_status()

            if not self.plc_status:
                self.white_light_signal = False
                self.uv_light_signal = False

                self.white_light_process = False
                self.uv_light_process = False

                self.training_trigger.clear()
                self.prediction_tigger.clear()
                return

            self.white_light_signal = bool(white_light_signal())
            self.uv_light_signal = bool(uv_light_signal())

            if not (self.training_start or self.prediction_start):
                self.training_trigger.clear()
                self.prediction_tigger.clear()
                return

            if not self.cam_worker:
                return

            frame = self.cam_worker.get_latest_frame()

            if frame is None:
                return

            # Reset processing flags when PLC signals go low
            if not self.white_light_signal:
                self.white_light_process = False

            if not self.uv_light_signal:
                self.uv_light_process = False

            # ================= TRAINING =================

            if self.training_start:

                if (
                    self.white_light_signal
                    and not self.white_light_process
                ):

                    if self.save_training_images(
                        frame,
                        self.job_id,
                        "top_white",
                        self.session_white_count + 1
                    ):

                        self.session_white_count += 1
                        self.white_light_process = True

                        self.training_trigger.set()

                        white_light_result(1)

                elif (
                    self.uv_light_signal
                    and not self.uv_light_process
                ):

                    if self.save_training_images(
                        frame,
                        self.job_id,
                        "top_uv",
                        self.session_uv_count + 1
                    ):

                        self.session_uv_count += 1
                        self.uv_light_process = True

                        self.training_trigger.set()

                        uv_light_result(1)

                return

            # ================= PREDICTION =================

            if self.prediction_start:

                if (
                    self.white_light_signal
                    and not self.white_light_process
                ):

                    self.white_light_process = True

                    # Set trigger type BEFORE trigger event
                    self.cam_worker.trigger_type = "white"

                    self.prediction_tigger.set()

                elif (
                    self.uv_light_signal
                    and not self.uv_light_process
                ):

                    self.uv_light_process = True

                    self.cam_worker.trigger_type = "uv"

                    self.prediction_tigger.set()

        except Exception as e:

            self.plc_status = False
            self.white_light_signal = False
            self.uv_light_signal = False

            self.training_trigger.clear()
            self.prediction_tigger.clear()

            error_log("PLC Connection Check", e)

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
            if trigger_type == "white":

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


    def save_training_images(self, image, job_id, position, sequence):
        if image is None or image.size == 0:
            return False
        folder = TRAINING_IMG / job_id / position
        folder.mkdir(parents=True, exist_ok=True)
        filename = f"{self.capture_session_id}_{sequence:06d}.bmp"
        return cv2.imwrite(str(folder / filename), image)


    @pyqtSlot(result=str)
    def training_job_options(self):
        try:
            jobs = sorted(
                folder.name for folder in TRAINING_IMG.iterdir()
                if folder.is_dir() and folder.name.casefold() != TIP_FOLDER_NAME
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
        if job.name.casefold() == TIP_FOLDER_NAME or job.parent != root or job.resolve() != job or not job.is_dir():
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
                "phase": "waiting" if capturing else "",
                "job_totals": self._training_job_totals(job_id),
            })
        except (OSError, RuntimeError) as exc:
            error_log("Training image counts", exc)
            return j({"ok": False})

    @pyqtSlot(str, result=str)
    def getTrainingImageItems(self, job_id):
        try:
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


    @pyqtSlot()
    def stopCamera(self):
        self.live_start = False

        if self.cam_worker:
            self.cam_worker.stop()

        if self.cam_thread:
            self.cam_thread.quit()
            self.cam_thread.wait(5000)

        self.cam_worker = None
        self.cam_thread = None


    @pyqtSlot(str, bool, str, str, result=str)
    def startTraining(self, job, select, material, count):

        try:
            if select:
                self.job_id = job
            else:
                self.job_id = f"{job}_{material}_{count}"

            if self.job_id.casefold() == TIP_FOLDER_NAME:
                return j({"ok": False, "message": "That folder is reserved for tip images."})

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

            self.active_job_id = self.job_id
            self.capture_session_id = time.time_ns()
            self.session_white_count = 0
            self.session_uv_count = 0
            self.white_light_process = False
            self.uv_light_process = False

            self.training_trigger.clear()

            self.cam_thread = QThread()

            self.cam_worker = CameraGrabWorker(
                self._create_and_open_camera_for_worker,
                mode="training",
                trigger_event=self.training_trigger
            )

            self.cam_worker.moveToThread(self.cam_thread)

            self.cam_worker.frame_signal.connect(
                self.frame_signal.emit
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
                "phase": "waiting",
                "job_id": self.active_job_id,
                "job_totals": self._training_job_totals(self.active_job_id),
                "message": "Waiting for PLC trigger."
            })

        except Exception as e:

            self.training_start = False
            self.training_trigger.clear()

            error_log("Start Training", e)

            return j({
                "ok": False,
                "message": str(e)
            })

    @pyqtSlot(result=str)
    def stopTraining(self):

        try:
            self.training_start = False
            self.training_trigger.clear()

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
                    "message": "PLC Not Connected."
                })

            if self.cam_thread and self.cam_thread.isRunning():
                return j({
                    "ok": False,
                    "message": "Camera is already running."
                })

            self.prediction_tigger.clear()

            self.white_light_process = False
            self.uv_light_process = False

            self.cam_thread = QThread()

            self.cam_worker = CameraGrabWorker(
                self._create_and_open_camera_for_worker,
                mode="prediction",
                trigger_event=self.prediction_tigger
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

            self.prediction_start = True
            self.training_start = False

            if not self.timer.isActive():
                self.timer.start(20)

            self.cam_thread.start()

            return j({
                "ok": True,
                "stage": "capturing",
                "phase": "waiting",
                "message": "Waiting for PLC trigger."
            })

        except Exception as e:

            self.prediction_start = False
            self.prediction_tigger.clear()

            error_log("Start Prediction", e)

            return j({
                "ok": False,
                "message": str(e)
            })
        

    @pyqtSlot(result=str)
    def stopPrediction(self):

        try:

            self.prediction_start = False

            self.prediction_tigger.clear()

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
        exposure = None

        try:
            cam = self._new_camera_instance()

            if cam is not None:
                try:
                    if exposure is not None:
                        ok = cam.open(exposure)
                    else:
                        ok = cam.open()
                except TypeError as e:
                    error_log("Error",e)
                    ok = cam.open()

                if ok:
                    print("✅ Main camera opened in worker")
                    return cam

                try:
                    cam.close()
                except Exception as e:
                    error_log("Error",e)
                    pass

        except Exception as e:
            error_log("Error",e)
            

        # Fallback webcam
        try:
            idx = self.settings.get("camera_index", 0)
            cam = Webcam(index=int(idx))
            ok = cam.open()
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
    def get_top_threshold(self):
        try:
            return j({"value": read_top_threshold()})
        except (ValueError, TypeError, OSError) as exc:
            error_log("Read top threshold", exc)
            return j({"message": "Could not read the top threshold."})

    @pyqtSlot(str, result=str)
    def set_top_threshold(self, value):
        try:
            return j({"value": write_top_threshold(value)})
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
            return j({"value": read_setup_setting(key)})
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
            if not isinstance(names, list) or len(names) > 1:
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
