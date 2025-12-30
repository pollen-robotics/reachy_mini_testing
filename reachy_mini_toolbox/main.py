"""Reachy Mini Debug & CI Validation Toolbox.

A comprehensive debugging and validation tool for Reachy Mini.
Features:
- Motor status check (daemon-on mode)
- Movement validation
- Audio recording, playback, listing, and download
- Camera capture and download
- Advanced head rotation validation test
"""

import base64
import logging
import os
import threading
import time
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

import cv2
import numpy as np
import soundfile as sf
from fastapi import FastAPI, HTTPException, Response
from fastapi.responses import FileResponse, StreamingResponse
from pydantic import BaseModel
from scipy.spatial.transform import Rotation as R

from reachy_mini import ReachyMini, ReachyMiniApp
from reachy_mini.utils import create_head_pose

logger = logging.getLogger(__name__)

# Storage paths
RECORDINGS_DIR = Path("/tmp/reachy_mini_toolbox/recordings")
CAPTURES_DIR = Path("/tmp/reachy_mini_toolbox/captures")
RECORDINGS_DIR.mkdir(parents=True, exist_ok=True)
CAPTURES_DIR.mkdir(parents=True, exist_ok=True)


# ==================== Data Models ====================

class MoveRequest(BaseModel):
    roll: float = 0.0
    pitch: float = 0.0
    yaw: float = 0.0
    duration: float = 1.0


class AntennaRequest(BaseModel):
    right: float = 0.0
    left: float = 0.0
    duration: float = 0.5


class RotationTestRequest(BaseModel):
    roll_angle: float = 90.0
    duration: float = 2.0


# ==================== State Manager ====================

@dataclass
class ToolboxState:
    """Shared state for the toolbox."""
    reachy_mini: ReachyMini | None = None
    is_recording_audio: bool = False
    audio_buffer: list = None
    audio_samplerate: int = 16000
    last_rotation_test: dict | None = None

    def __post_init__(self):
        self.audio_buffer = []


state = ToolboxState()


# ==================== Main App ====================

class ReachyMiniToolbox(ReachyMiniApp):
    """Reachy Mini Debug & CI Validation Toolbox."""

    custom_app_url: str | None = "http://0.0.0.0:8042"
    request_media_backend: str | None = "gstreamer"  # Use GStreamer for on-device camera

    def run(self, reachy_mini: ReachyMini, stop_event: threading.Event):
        global state
        state.reachy_mini = reachy_mini

        # Ensure camera pipeline is started
        if reachy_mini.media.camera is not None and hasattr(reachy_mini.media.camera, 'pipeline'):
            from gi.repository import Gst
            pipeline = reachy_mini.media.camera.pipeline
            if pipeline.get_state(0).state != Gst.State.PLAYING:
                reachy_mini.media.camera.open()
                time.sleep(0.5)

        # Setup all API endpoints
        self._setup_endpoints()

        logger.info("Reachy Mini Toolbox ready")

        # Main loop - keep app alive
        while not stop_event.is_set():
            time.sleep(0.1)

    def _setup_endpoints(self):
        """Setup all FastAPI endpoints."""
        app = self.settings_app

        # ==================== Status Endpoints ====================

        @app.get("/api/status")
        async def get_status():
            """Get overall robot status."""
            if state.reachy_mini is None:
                raise HTTPException(503, "Robot not connected")

            try:
                head_joints, antenna_joints = state.reachy_mini.get_current_joint_positions()
                head_pose = state.reachy_mini.get_current_head_pose()

                # Extract euler angles from head pose
                rotation = R.from_matrix(head_pose[:3, :3])
                euler = rotation.as_euler('xyz', degrees=True)

                return {
                    "connected": True,
                    "head_joints": head_joints,
                    "antenna_joints": antenna_joints,
                    "head_pose": {
                        "roll": float(euler[0]),
                        "pitch": float(euler[1]),
                        "yaw": float(euler[2]),
                    },
                    "timestamp": datetime.now().isoformat()
                }
            except Exception as e:
                return {"connected": False, "error": str(e)}

        @app.get("/api/motor_status")
        async def get_motor_status():
            """Get detailed motor status."""
            if state.reachy_mini is None:
                raise HTTPException(503, "Robot not connected")

            try:
                head_joints, antenna_joints = state.reachy_mini.get_current_joint_positions()

                motors = {
                    "body_rotation": {"position": np.rad2deg(head_joints[0]), "unit": "deg"},
                    "stewart_1": {"position": np.rad2deg(head_joints[1]), "unit": "deg"},
                    "stewart_2": {"position": np.rad2deg(head_joints[2]), "unit": "deg"},
                    "stewart_3": {"position": np.rad2deg(head_joints[3]), "unit": "deg"},
                    "stewart_4": {"position": np.rad2deg(head_joints[4]), "unit": "deg"},
                    "stewart_5": {"position": np.rad2deg(head_joints[5]), "unit": "deg"},
                    "stewart_6": {"position": np.rad2deg(head_joints[6]), "unit": "deg"},
                    "right_antenna": {"position": np.rad2deg(antenna_joints[0]), "unit": "deg"},
                    "left_antenna": {"position": np.rad2deg(antenna_joints[1]), "unit": "deg"},
                }

                return {
                    "motors": motors,
                    "timestamp": datetime.now().isoformat()
                }
            except Exception as e:
                raise HTTPException(500, str(e))

        # ==================== Movement Endpoints ====================

        @app.post("/api/move_head")
        async def move_head(req: MoveRequest):
            """Move head to specified orientation."""
            if state.reachy_mini is None:
                raise HTTPException(503, "Robot not connected")

            try:
                target_pose = create_head_pose(
                    roll=req.roll,
                    pitch=req.pitch,
                    yaw=req.yaw,
                    degrees=True
                )
                state.reachy_mini.goto_target(head=target_pose, duration=req.duration)
                return {"success": True, "message": f"Moved to roll={req.roll}, pitch={req.pitch}, yaw={req.yaw}"}
            except Exception as e:
                raise HTTPException(500, str(e))

        @app.post("/api/move_antennas")
        async def move_antennas(req: AntennaRequest):
            """Move antennas to specified positions."""
            if state.reachy_mini is None:
                raise HTTPException(503, "Robot not connected")

            try:
                antennas = np.deg2rad([req.right, req.left])
                state.reachy_mini.goto_target(antennas=antennas, duration=req.duration)
                return {"success": True, "message": f"Antennas moved to right={req.right}, left={req.left}"}
            except Exception as e:
                raise HTTPException(500, str(e))

        @app.post("/api/go_to_zero")
        async def go_to_zero():
            """Move to zero/neutral position."""
            if state.reachy_mini is None:
                raise HTTPException(503, "Robot not connected")

            try:
                state.reachy_mini.goto_target(
                    head=np.eye(4),
                    antennas=[0.0, 0.0],
                    duration=1.5
                )
                return {"success": True, "message": "Moved to zero position"}
            except Exception as e:
                raise HTTPException(500, str(e))

        @app.post("/api/wake_up")
        async def wake_up():
            """Execute wake up behavior."""
            if state.reachy_mini is None:
                raise HTTPException(503, "Robot not connected")

            try:
                state.reachy_mini.wake_up()
                return {"success": True, "message": "Wake up complete"}
            except Exception as e:
                raise HTTPException(500, str(e))

        @app.post("/api/go_to_sleep")
        async def go_to_sleep():
            """Execute sleep behavior."""
            if state.reachy_mini is None:
                raise HTTPException(503, "Robot not connected")

            try:
                state.reachy_mini.goto_sleep()
                return {"success": True, "message": "Sleep complete"}
            except Exception as e:
                raise HTTPException(500, str(e))

        # ==================== Audio Endpoints ====================

        @app.post("/api/audio/start_recording")
        async def start_audio_recording():
            """Start recording audio."""
            if state.reachy_mini is None:
                raise HTTPException(503, "Robot not connected")

            try:
                state.audio_buffer = []
                state.is_recording_audio = True
                state.audio_samplerate = state.reachy_mini.media.get_input_audio_samplerate()
                state.reachy_mini.media.start_recording()

                # Start background thread to collect audio
                def collect_audio():
                    while state.is_recording_audio:
                        sample = state.reachy_mini.media.get_audio_sample()
                        if sample is not None:
                            state.audio_buffer.append(sample)
                        time.sleep(0.05)

                threading.Thread(target=collect_audio, daemon=True).start()

                return {"success": True, "message": "Recording started", "samplerate": state.audio_samplerate}
            except Exception as e:
                raise HTTPException(500, str(e))

        @app.post("/api/audio/stop_recording")
        async def stop_audio_recording():
            """Stop recording and save audio file."""
            if state.reachy_mini is None:
                raise HTTPException(503, "Robot not connected")

            try:
                state.is_recording_audio = False
                state.reachy_mini.media.stop_recording()
                time.sleep(0.1)  # Allow collection thread to finish

                if not state.audio_buffer:
                    return {"success": False, "message": "No audio recorded"}

                # Concatenate all audio chunks
                audio_data = np.concatenate(state.audio_buffer, axis=0)

                # Use only first channel if stereo
                if audio_data.ndim > 1:
                    audio_data = audio_data[:, 0]

                # Save to file
                timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
                filename = f"recording_{timestamp}.wav"
                filepath = RECORDINGS_DIR / filename

                sf.write(filepath, audio_data, state.audio_samplerate)

                duration = len(audio_data) / state.audio_samplerate

                return {
                    "success": True,
                    "filename": filename,
                    "duration": duration,
                    "samplerate": state.audio_samplerate
                }
            except Exception as e:
                raise HTTPException(500, str(e))

        @app.get("/api/audio/list")
        async def list_recordings():
            """List all saved recordings."""
            recordings = []
            for f in sorted(RECORDINGS_DIR.glob("*.wav"), reverse=True):
                try:
                    info = sf.info(str(f))
                    recordings.append({
                        "filename": f.name,
                        "duration": info.duration,
                        "samplerate": info.samplerate,
                        "size_kb": f.stat().st_size / 1024,
                        "created": datetime.fromtimestamp(f.stat().st_ctime).isoformat()
                    })
                except Exception:
                    recordings.append({"filename": f.name, "error": "Could not read file info"})

            return {"recordings": recordings}

        @app.get("/api/audio/download/{filename}")
        async def download_recording(filename: str):
            """Download a recording file."""
            filepath = RECORDINGS_DIR / filename
            if not filepath.exists():
                raise HTTPException(404, "Recording not found")

            return FileResponse(
                filepath,
                media_type="audio/wav",
                filename=filename
            )

        @app.post("/api/audio/play/{filename}")
        async def play_recording(filename: str):
            """Play a recording through the robot's speaker."""
            if state.reachy_mini is None:
                raise HTTPException(503, "Robot not connected")

            filepath = RECORDINGS_DIR / filename
            if not filepath.exists():
                raise HTTPException(404, "Recording not found")

            try:
                state.reachy_mini.media.play_sound(str(filepath))
                return {"success": True, "message": f"Playing {filename}"}
            except Exception as e:
                raise HTTPException(500, str(e))

        @app.delete("/api/audio/delete/{filename}")
        async def delete_recording(filename: str):
            """Delete a recording."""
            filepath = RECORDINGS_DIR / filename
            if not filepath.exists():
                raise HTTPException(404, "Recording not found")

            filepath.unlink()
            return {"success": True, "message": f"Deleted {filename}"}

        # ==================== Camera Endpoints ====================

        def get_frame_with_retry(timeout: float = 30.0) -> np.ndarray | None:
            """Get a camera frame with retry logic."""
            if state.reachy_mini is None:
                return None

            start_time = time.time()
            while time.time() - start_time < timeout:
                frame = state.reachy_mini.media.get_frame()
                if frame is not None:
                    return frame
                time.sleep(0.1)
            return None

        @app.get("/api/camera/capture")
        async def capture_image():
            """Capture and return current camera frame as base64 JPEG."""
            if state.reachy_mini is None:
                raise HTTPException(503, "Robot not connected")

            try:
                frame = get_frame_with_retry(timeout=5.0)
                if frame is None:
                    raise HTTPException(503, "No camera frame available after timeout")

                _, buffer = cv2.imencode('.jpg', frame, [cv2.IMWRITE_JPEG_QUALITY, 90])
                b64 = base64.b64encode(buffer).decode('utf-8')
                return {"image": b64, "timestamp": datetime.now().isoformat()}
            except HTTPException:
                raise
            except Exception as e:
                raise HTTPException(500, str(e))

        @app.get("/api/camera/stream")
        async def camera_stream():
            """Stream camera frames as MJPEG."""
            if state.reachy_mini is None:
                raise HTTPException(503, "Robot not connected")

            def generate():
                while True:
                    frame = state.reachy_mini.media.get_frame()
                    if frame is not None:
                        _, buffer = cv2.imencode('.jpg', frame)
                        frame_bytes = buffer.tobytes()
                        yield (b'--frame\r\n'
                               b'Content-Type: image/jpeg\r\n\r\n' + frame_bytes + b'\r\n')
                    time.sleep(0.033)

            return StreamingResponse(
                generate(),
                media_type='multipart/x-mixed-replace; boundary=frame'
            )

        @app.post("/api/camera/save")
        async def save_capture():
            """Save current frame to file."""
            if state.reachy_mini is None:
                raise HTTPException(503, "Robot not connected")

            try:
                frame = get_frame_with_retry(timeout=5.0)
                if frame is None:
                    raise HTTPException(503, "No camera frame available after timeout")

                timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
                filename = f"capture_{timestamp}.jpg"
                filepath = CAPTURES_DIR / filename

                cv2.imwrite(str(filepath), frame)

                return {
                    "success": True,
                    "filename": filename,
                    "path": str(filepath)
                }
            except HTTPException:
                raise
            except Exception as e:
                raise HTTPException(500, str(e))

        @app.get("/api/camera/list")
        async def list_captures():
            """List all saved captures."""
            captures = []
            for f in sorted(CAPTURES_DIR.glob("*.jpg"), reverse=True):
                captures.append({
                    "filename": f.name,
                    "size_kb": f.stat().st_size / 1024,
                    "created": datetime.fromtimestamp(f.stat().st_ctime).isoformat()
                })
            return {"captures": captures}

        @app.get("/api/camera/download/{filename}")
        async def download_capture(filename: str):
            """Download a capture file."""
            filepath = CAPTURES_DIR / filename
            if not filepath.exists():
                raise HTTPException(404, "Capture not found")

            return FileResponse(
                filepath,
                media_type="image/jpeg",
                filename=filename
            )

        @app.delete("/api/camera/delete/{filename}")
        async def delete_capture(filename: str):
            """Delete a capture."""
            filepath = CAPTURES_DIR / filename
            if not filepath.exists():
                raise HTTPException(404, "Capture not found")

            filepath.unlink()
            return {"success": True, "message": f"Deleted {filename}"}

        # ==================== Rotation Validation Test ====================

        @app.post("/api/test/rotation_validation")
        async def run_rotation_validation(req: RotationTestRequest):
            """Run the advanced rotation validation test.

            Steps:
            1. Move to zero position
            2. Capture image
            3. Roll head by specified angle
            4. Capture image
            5. Compute rotation between images
            6. Compare expected vs actual rotation
            """
            if state.reachy_mini is None:
                raise HTTPException(503, "Robot not connected")

            try:
                results = {"steps": [], "success": False}

                # Step 1: Go to zero position
                results["steps"].append({"step": "go_to_zero", "status": "started"})
                state.reachy_mini.goto_target(head=np.eye(4), antennas=[0.0, 0.0], duration=1.5)
                time.sleep(0.5)  # Stabilization
                results["steps"][-1]["status"] = "completed"

                # Step 2: Capture image at zero position
                results["steps"].append({"step": "capture_zero", "status": "started"})
                image_zero = get_frame_with_retry(timeout=5.0)
                if image_zero is None:
                    raise Exception("No camera frame available after timeout")
                gray_zero = cv2.cvtColor(image_zero, cv2.COLOR_BGR2GRAY)

                # Save for reference
                timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
                zero_filename = f"rotation_test_{timestamp}_zero.jpg"
                cv2.imwrite(str(CAPTURES_DIR / zero_filename), image_zero)
                results["steps"][-1]["status"] = "completed"
                results["steps"][-1]["filename"] = zero_filename

                # Step 3: Roll head
                results["steps"].append({
                    "step": "roll_head",
                    "status": "started",
                    "target_angle": req.roll_angle
                })
                target_pose = create_head_pose(roll=req.roll_angle, pitch=0, yaw=0, degrees=True)
                state.reachy_mini.goto_target(head=target_pose, duration=req.duration)
                time.sleep(0.5)  # Stabilization
                results["steps"][-1]["status"] = "completed"

                # Step 4: Capture image at rolled position
                results["steps"].append({"step": "capture_rolled", "status": "started"})
                image_rolled = get_frame_with_retry(timeout=5.0)
                if image_rolled is None:
                    raise Exception("No camera frame available after timeout")
                gray_rolled = cv2.cvtColor(image_rolled, cv2.COLOR_BGR2GRAY)

                rolled_filename = f"rotation_test_{timestamp}_rolled.jpg"
                cv2.imwrite(str(CAPTURES_DIR / rolled_filename), image_rolled)
                results["steps"][-1]["status"] = "completed"
                results["steps"][-1]["filename"] = rolled_filename

                # Step 5: Compute rotation between images
                results["steps"].append({"step": "compute_rotation", "status": "started"})

                # Use ORB feature detection
                orb = cv2.ORB_create(nfeatures=500)
                kp1, des1 = orb.detectAndCompute(gray_zero, None)
                kp2, des2 = orb.detectAndCompute(gray_rolled, None)

                if des1 is None or des2 is None or len(kp1) < 10 or len(kp2) < 10:
                    results["steps"][-1]["status"] = "failed"
                    results["steps"][-1]["error"] = "Not enough features detected"
                    results["computed_rotation"] = None
                else:
                    # Match features
                    bf = cv2.BFMatcher(cv2.NORM_HAMMING, crossCheck=True)
                    matches = bf.match(des1, des2)
                    matches = sorted(matches, key=lambda x: x.distance)[:50]

                    if len(matches) < 10:
                        results["steps"][-1]["status"] = "failed"
                        results["steps"][-1]["error"] = "Not enough matches"
                        results["computed_rotation"] = None
                    else:
                        # Extract matched points
                        pts1 = np.float32([kp1[m.queryIdx].pt for m in matches])
                        pts2 = np.float32([kp2[m.trainIdx].pt for m in matches])

                        # Estimate affine transformation
                        M, inliers = cv2.estimateAffinePartial2D(pts1, pts2)

                        if M is not None:
                            # Extract rotation angle from transformation matrix
                            computed_rotation = np.rad2deg(np.arctan2(M[1, 0], M[0, 0]))
                            results["computed_rotation"] = float(computed_rotation)
                            results["steps"][-1]["status"] = "completed"

                            # The image rotation should be approximately opposite to head roll
                            # (when head rolls right, image content appears to roll left)
                            expected_image_rotation = -req.roll_angle
                            error = float(abs(computed_rotation - expected_image_rotation))

                            results["expected_rotation"] = float(expected_image_rotation)
                            results["rotation_error"] = error
                            results["success"] = bool(error < 15)  # Allow 15 degree tolerance
                            results["num_matches"] = len(matches)
                            results["num_inliers"] = int(np.sum(inliers)) if inliers is not None else 0
                        else:
                            results["steps"][-1]["status"] = "failed"
                            results["steps"][-1]["error"] = "Could not estimate transformation"
                            results["computed_rotation"] = None

                # Step 6: Return to zero
                results["steps"].append({"step": "return_to_zero", "status": "started"})
                state.reachy_mini.goto_target(head=np.eye(4), duration=1.0)
                results["steps"][-1]["status"] = "completed"

                state.last_rotation_test = results
                return results

            except Exception as e:
                raise HTTPException(500, str(e))

        @app.get("/api/test/last_rotation_result")
        async def get_last_rotation_result():
            """Get the last rotation test result."""
            if state.last_rotation_test is None:
                return {"message": "No test has been run yet"}
            return state.last_rotation_test


if __name__ == "__main__":
    app = ReachyMiniToolbox()
    try:
        app.wrapped_run()
    except KeyboardInterrupt:
        app.stop()
