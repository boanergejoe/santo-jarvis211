"""core/gesture_vision.py — hand features from a webcam frame, no Qt.

S.A.N.T.O already ships OpenCV.  This module turns a BGR frame into the
`HandFeatures` consumed by `core.gesture_space.GestureSpace`:

* If a MediaPipe hand-landmarker model is available (``SANTO_HAND_MODEL`` or
  ``assets/models/hand_landmarker.task``) and the already-installed optional
  ``mediapipe`` package can load it, the real 21 landmarks are used.  Nothing is
  downloaded or added to requirements; without the model the next path runs.
* Otherwise OpenCV extracts skin blobs, convex-hull fingertip clusters and a
  pinch proxy.  It is less precise than MediaPipe but needs no new dependency
  and keeps every HOLO-style gesture available on a plain install.

Camera work belongs on a worker thread.  This module never imports Qt.
"""
from __future__ import annotations

import math
import os
import time
from pathlib import Path

from core.gesture_space import HandFeatures, metrics_from_landmarks

_FRAME_W = 320
_FRAME_H = 240
_MP = None
_MP_MODEL = ""
_MP_LAST_TS = 0.0

# Configured MediaPipe gates. These are input thresholds, not a measured score:
# a frame below any of them is discarded before landmarks reach GestureSpace.
MIN_DETECTION_CONFIDENCE = 0.6
MIN_PRESENCE_CONFIDENCE = 0.6
MIN_TRACKING_CONFIDENCE = 0.6


def clamp_sensitivity(sensitivity: float = 0.5) -> float:
    """Return a settings value as a finite 0..1 sensitivity (zero is valid)."""
    try:
        value = float(sensitivity)
    except (TypeError, ValueError):
        return 0.5
    if not math.isfinite(value):
        return 0.5
    return max(0.0, min(1.0, value))


def min_contour_area(sensitivity: float = 0.5) -> float:
    """Minimum hand-blob area for the OpenCV fallback, in a 320x240 frame.

    Higher sensitivity numbers make a gesture easier to trigger. Values outside
    0..1 are clamped so a bad settings file cannot disable detection entirely.
    """
    return 900.0 - 620.0 * clamp_sensitivity(sensitivity)


def model_path() -> Path | None:
    """An optional local MediaPipe model; no network fetch, ever."""
    configured = os.environ.get("SANTO_HAND_MODEL", "").strip()
    candidates = ([Path(configured)] if configured else []) + [
        Path(__file__).resolve().parent.parent / "assets" / "models" / "hand_landmarker.task"
    ]
    for candidate in candidates:
        try:
            if candidate.is_file() and candidate.stat().st_size > 100_000:
                return candidate
        except OSError:
            continue
    return None


def _mediapipe_hands(frame, width: int, height: int, path: Path) -> list[HandFeatures] | None:
    global _MP, _MP_MODEL, _MP_LAST_TS
    try:
        import mediapipe as mp
        from mediapipe.tasks.python import vision
    except Exception:
        return None
    try:
        if _MP is None or _MP_MODEL != str(path):
            base = Path(mp.__file__).resolve().parent.parent / "tasks" / "wasm"
            files = vision.FilesetResolver.for_vision_tasks(str(base))
            options = vision.HandLandmarkerOptions(
                base_options=vision.BaseOptions(model_asset_path=str(path),
                                                delegate=vision.BaseOptions.Delegate.CPU),
                running_mode=vision.RunningMode.VIDEO,
                num_hands=2,
                min_hand_detection_confidence=MIN_DETECTION_CONFIDENCE,
                min_hand_presence_confidence=MIN_PRESENCE_CONFIDENCE,
                min_tracking_confidence=MIN_TRACKING_CONFIDENCE,
            )
            _MP = vision.HandLandmarker.create_from_options(options)
            _MP_MODEL = str(path)
        import cv2
        rgb = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
        now = int(time.monotonic() * 1000)
        _MP_LAST_TS = max(now, _MP_LAST_TS + 1)
        image = mp.Image(image_format=mp.ImageFormat.SRGB, data=rgb)
        result = _MP.detect_for_video(image, _MP_LAST_TS)
        out = []
        for landmarks in (result.hand_landmarks or [])[:2]:
            features = metrics_from_landmarks(
                [(p.x, p.y) for p in landmarks], width, height,
                video_size=(frame.shape[1], frame.shape[0]))
            if features is not None:
                out.append(features)
        return out
    except Exception:
        # A bad model or API mismatch must never kill the OpenCV fallback.
        return None


def _angle_clusters(points, centre, radius: float) -> list[tuple[float, float, tuple[float, float]]]:
    """Cluster convex-hull points around the palm and keep the best radial peak."""
    groups: list[list[tuple[float, float, tuple[float, float]]]] = []
    for px, py in points:
        angle = math.atan2(py - centre[1], px - centre[0])
        r = math.hypot(px - centre[0], py - centre[1])
        if r < radius * 0.42:
            continue
        if not groups or abs(angle - groups[-1][-1][0]) > 0.46:
            groups.append([])
        groups[-1].append((angle, r, (px, py)))
    out = []
    for group in groups:
        angle, r, point = max(group, key=lambda item: item[1])
        out.append((angle, r / max(1.0, radius), point))
    out.sort(key=lambda item: item[1], reverse=True)
    return out[:5]


def _features_from_contour(contour, width: int, height: int) -> HandFeatures | None:
    import cv2
    import numpy as np

    moments = cv2.moments(contour)
    if not moments.get("m00"):
        return None
    cx = moments["m10"] / moments["m00"]
    cy = moments["m01"] / moments["m00"]
    hull = cv2.convexHull(contour)
    points = [(float(p[0][0]), float(p[0][1])) for p in hull]
    if len(points) < 3:
        return None
    radius = max(math.hypot(x - cx, y - cy) for x, y in points)
    if radius < 8:
        return None
    clusters = _angle_clusters(points, (cx, cy), radius)
    if not clusters:
        return None
    scale_x, scale_y = width / _FRAME_W, height / _FRAME_H
    palm = (cx * scale_x, cy * scale_y)
    radius_px = radius * (scale_x + scale_y) / 2.0

    # Four finger extension ratios: strong peaks read as open, weak as curled.
    ratios = [min(2.0, item[1] * 1.5) for item in clusters[:4]]
    ratios += [0.6] * (4 - len(ratios))
    tips = tuple(ratios[:4])
    open_hand = all(t > 1.45 for t in tips)
    openish = all(t > 1.32 for t in tips)
    fist = all(t < 1.05 for t in tips)
    extended = sum(1 for item in clusters if item[1] > 0.62)
    point = extended == 1 and tips[0] > 1.45
    peace = extended == 2 and tips[0] > 1.45 and tips[1] > 1.45

    # A pinch brings two fingertips much closer than the palm-to-tip radius.
    candidate_points = [point for _angle, _ratio, point in clusters]
    closest = min((dist2(a, b) for i, a in enumerate(candidate_points)
                   for b in candidate_points[i + 1:]), default=radius)
    pinch = closest / radius
    if extended <= 2 and pinch < 0.30:
        pass  # a real pinch; keep the low ratio
    elif open_hand or peace:
        pinch = max(pinch, 0.9)

    if pinch < 0.30 and len(candidate_points) >= 2:
        a, b = min(((a, b) for i, a in enumerate(candidate_points)
                    for b in candidate_points[i + 1:]),
                   key=lambda pair: dist2(pair[0], pair[1]))
        tip = ((a[0] + b[0]) / 2.0 * scale_x, (a[1] + b[1]) / 2.0 * scale_y)
    else:
        px, py = clusters[0][2]
        tip = (px * scale_x, py * scale_y)
    return HandFeatures(
        palm=palm,
        tip=tip,
        span=radius / max(_FRAME_W, _FRAME_H),
        span_px=radius_px,
        pinch=pinch,
        tips=tips,
        open=open_hand,
        openish=openish,
        fist=fist,
        point=point,
        peace=peace,
    )


def dist2(a, b) -> float:
    return math.hypot(a[0] - b[0], a[1] - b[1])


def detect_hands(frame, width: int, height: int,
                 sensitivity: float = 0.5) -> list[HandFeatures]:
    """Return up to two hands in screen coordinates for one video frame."""
    width, height = max(320, int(width)), max(240, int(height))
    path = model_path()
    if path is not None:
        precise = _mediapipe_hands(frame, width, height, path)
        if precise is not None:
            return precise
    try:
        import cv2
        import numpy as np
    except Exception:
        return []
    try:
        small = cv2.resize(frame, (_FRAME_W, _FRAME_H))
        small = cv2.flip(small, 1)
        ycrcb = cv2.cvtColor(small, cv2.COLOR_BGR2YCrCb)
        mask = cv2.inRange(ycrcb, (0, 133, 77), (255, 173, 127))
        mask = cv2.morphologyEx(mask, cv2.MORPH_OPEN, np.ones((3, 3), np.uint8))
        mask = cv2.dilate(mask, np.ones((5, 5), np.uint8), iterations=1)
        contours, _ = cv2.findContours(mask, cv2.RETR_EXTERNAL,
                                       cv2.CHAIN_APPROX_SIMPLE)
        contours = [c for c in contours
                    if cv2.contourArea(c) >= min_contour_area(sensitivity)]
        contours.sort(key=cv2.contourArea, reverse=True)
        out = []
        for contour in contours[:2]:
            features = _features_from_contour(contour, width, height)
            if features is not None:
                out.append(features)
        return out
    except Exception:
        return []
