# -*- coding: utf-8 -*-

# Copyright (c) 2025 Beijing Volcano Engine Technology Co., Ltd.
# SPDX-License-Identifier: Apache-2.0

"""
Screenshot management routes
"""

import asyncio
import os
import threading
import time
from typing import List, Optional

from fastapi import APIRouter, Depends
from fastapi.responses import JSONResponse
from pydantic import BaseModel

from opencontext.config.global_config import GlobalConfig
from opencontext.context_capture.camera_capture import capture_camera_burst
from opencontext.server.middleware.auth import auth_dependency
from opencontext.server.opencontext import OpenContext
from opencontext.server.utils import convert_resp, get_context_lab
from opencontext.utils.logging_utils import get_logger

logger = get_logger(__name__)
router = APIRouter(tags=["screenshots"])

# Reuse one camera burst for uploads arriving in the same capture cycle.
_camera_lock = threading.Lock()
_camera_cache = {"ts": 0.0, "paths": []}  # type: dict


def _resolve_camera_paths_sync() -> Optional[List[str]]:
    """Capture a short webcam burst when the UI uploads a screenshot.

    MineContext's native "Start Recording" flow captures the desktop in Electron
    and uploads it here. Pairing the camera at this point guarantees that the
    screenshot shown in the native UI and the camera frames sent to the VLM come
    from the same moment.
    """
    try:
        config = GlobalConfig.get_instance()
        camera_config = config.get_config("capture.screenshot.camera") or {}
        if not isinstance(camera_config, dict) or not camera_config.get("enabled", False):
            return None

        with _camera_lock:
            now = time.monotonic()
            cached = _camera_cache.get("paths") or []
            if cached and (now - float(_camera_cache.get("ts", 0.0))) < 3.0:
                return [p for p in cached if os.path.exists(p)]

            storage_path = config.get_config("capture.screenshot.storage_path") or ""
            if not storage_path or "${" in str(storage_path):
                storage_path = os.path.join(
                    os.environ.get("CONTEXT_PATH", "."), "screenshots"
                )
            paths = capture_camera_burst(camera_config, str(storage_path))
            if paths:
                _camera_cache["ts"] = time.monotonic()
                _camera_cache["paths"] = list(paths)
            return paths or None
    except Exception as exc:
        logger.warning(f"Failed to pair camera frames with screenshot: {exc}")
        return None


async def _resolve_camera_paths() -> Optional[List[str]]:
    # Keep the event loop responsive; a burst takes ~1-2 seconds.
    return await asyncio.to_thread(_resolve_camera_paths_sync)


class AddScreenshotRequest(BaseModel):
    path: str
    window: str
    create_time: str
    source: str = "unknown"
    # Optional same-moment webcam frames to analyze together with the desktop screenshot.
    camera_path: Optional[str] = None
    camera_paths: Optional[List[str]] = None


class AddScreenshotsRequest(BaseModel):
    screenshots: List[AddScreenshotRequest]


@router.post("/api/add_screenshot", response_class=JSONResponse)
async def add_screenshot(
    request: AddScreenshotRequest,
    opencontext: OpenContext = Depends(get_context_lab),
    _auth: str = auth_dependency,
):
    try:
        camera_paths = (
            [request.camera_path] if request.camera_path else None
        ) or request.camera_paths
        auto_paired = False
        if not camera_paths:
            camera_paths = await _resolve_camera_paths()
            auto_paired = bool(camera_paths)
        err_msg = opencontext.add_screenshot(
            request.path,
            request.window,
            request.create_time,
            request.source,
            camera_paths=camera_paths,
        )
        if err_msg:
            return convert_resp(code=400, status=400, message=err_msg)
        if auto_paired:
            logger.info(
                f"Paired uploaded screenshot with {len(camera_paths or [])} camera frame(s)"
            )
        return convert_resp(message="Screenshot added successfully")
    except Exception as e:
        logger.exception(f"Error adding screenshot: {e}")
    return convert_resp(code=500, status=500, message="Internal server error")


@router.post("/api/add_screenshots", response_class=JSONResponse)
async def add_screenshots(
    request: AddScreenshotsRequest,
    opencontext: OpenContext = Depends(get_context_lab),
    _auth: str = auth_dependency,
):
    try:
        shared_camera_paths = None
        if any(
            not (s.camera_path or s.camera_paths) for s in request.screenshots
        ):
            shared_camera_paths = await _resolve_camera_paths()
        for screenshot in request.screenshots:
            camera_paths = (
                ([screenshot.camera_path] if screenshot.camera_path else None)
                or screenshot.camera_paths
                or shared_camera_paths
            )
            err_msg = opencontext.add_screenshot(
                screenshot.path,
                screenshot.window,
                screenshot.create_time,
                screenshot.source,
                camera_paths=camera_paths,
            )
            if err_msg:
                return convert_resp(code=400, status=400, message=err_msg)
        return convert_resp(message="Screenshots added successfully")
    except Exception as e:
        logger.exception(f"Error adding screenshots: {e}")
    return convert_resp(code=500, status=500, message="Internal server error")
