# -*- coding: utf-8 -*-

"""Short webcam burst capture used to pair a camera frame with an uploaded screenshot.

The camera is opened only for the duration of one burst and is always released in
``finally`` so the LED is not kept on continuously.
"""

import os
import time
from datetime import datetime
from typing import Any, Dict, List

from opencontext.utils.logging_utils import get_logger

logger = get_logger(__name__)


def _prune_camera_files(camera_dir: str, keep: int = 1500) -> None:
    try:
        files = [
            os.path.join(camera_dir, name)
            for name in os.listdir(camera_dir)
            if name.lower().endswith(".jpg")
        ]
        if len(files) <= keep:
            return
        files.sort(key=lambda p: os.path.getmtime(p), reverse=True)
        for old in files[keep:]:
            try:
                os.remove(old)
            except OSError:
                pass
    except Exception:
        pass


def capture_camera_burst(camera_config: Dict[str, Any], storage_path: str) -> List[str]:
    """Capture one webcam still frame and release the camera immediately."""
    if not isinstance(camera_config, dict) or not camera_config.get("enabled", False):
        return []

    device_index = max(0, int(camera_config.get("device_index", 0)))
    frames = max(1, min(6, int(camera_config.get("frames", 1))))
    frame_interval_ms = max(0, min(2000, int(camera_config.get("frame_interval_ms", 350))))
    warmup_ms = max(0, min(5000, int(camera_config.get("warmup_ms", 800))))
    max_width = max(160, int(camera_config.get("max_width", 960)))
    jpeg_quality = max(30, min(95, int(camera_config.get("jpeg_quality", 82))))

    try:
        import cv2
    except Exception as exc:
        logger.warning(f"Camera capture skipped: OpenCV unavailable ({exc})")
        return []

    camera_dir = os.path.join(storage_path, "camera")
    os.makedirs(camera_dir, exist_ok=True)

    cap = None
    paths: List[str] = []
    try:
        for backend, backend_name in (
            (getattr(cv2, "CAP_DSHOW", 700), "DSHOW"),
            (getattr(cv2, "CAP_MSMF", 1400), "MSMF"),
            (getattr(cv2, "CAP_ANY", 0), "ANY"),
        ):
            try:
                candidate = cv2.VideoCapture(device_index, backend)
                if candidate.isOpened():
                    cap = candidate
                    logger.info(f"Camera opened for burst via {backend_name}")
                    break
                candidate.release()
            except Exception:
                try:
                    candidate.release()
                except Exception:
                    pass

        if cap is None or not cap.isOpened():
            logger.warning(f"Camera device {device_index} could not be opened")
            return []

        # Warm up until the first frames are exposed / auto-exposure settles.
        warmup_deadline = time.time() + warmup_ms / 1000.0
        max_warmup_reads = max(3, int(warmup_ms / 50) + 3)
        for _ in range(max_warmup_reads):
            cap.read()
            if time.time() >= warmup_deadline:
                break

        stamp = datetime.now().strftime("%Y%m%d_%H%M%S_%f")
        for index in range(1, frames + 1):
            ok, frame = cap.read()
            if not ok or frame is None:
                logger.debug(f"Camera burst frame {index} read failed")
                continue
            if max_width and frame.shape[1] > max_width:
                scale = max_width / float(frame.shape[1])
                frame = cv2.resize(
                    frame,
                    (max_width, max(1, int(frame.shape[0] * scale))),
                    interpolation=cv2.INTER_AREA,
                )
            out_path = os.path.join(camera_dir, f"camera_{stamp}_{index}.jpg")
            if cv2.imwrite(
                out_path, frame, [int(cv2.IMWRITE_JPEG_QUALITY), jpeg_quality]
            ) and os.path.exists(out_path):
                paths.append(os.path.abspath(out_path))
            if index < frames and frame_interval_ms > 0:
                time.sleep(frame_interval_ms / 1000.0)
    except Exception as exc:
        logger.warning(f"Camera burst capture failed: {exc}")
    finally:
        if cap is not None:
            try:
                cap.release()
            except Exception:
                pass

    if paths:
        _prune_camera_files(camera_dir)
        logger.info(f"Captured {len(paths)} camera frame(s) for uploaded screenshot")
    return paths
