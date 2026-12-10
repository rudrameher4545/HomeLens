"""Face detection (SCRFD), 5-point alignment, quality assessment and ArcFace embeddings via ONNX Runtime.

Pre/post-processing follows the reference InsightFace implementations for these exact model files.
"""
from __future__ import annotations

import json
import logging
import math
import threading
from dataclasses import dataclass, field
from pathlib import Path

import cv2
import numpy as np
import onnxruntime as ort

from ..settings import FACE_DETAIL_MIN_SIDE

log = logging.getLogger(__name__)

DETECTOR_FILE = "det_10g.onnx"
EMBEDDER_FILE = "w600k_r50.onnx"
MODEL_ID = "scrfd10g+arcface-w600k-r50"          # identity of the embedding space
PREPROCESS_VERSION = "align5pt-112-v1"           # alignment / normalisation recipe
EMBED_DIM = 512

ARCFACE_DST = np.array([[38.2946, 51.6963], [73.5318, 51.5014], [56.0252, 71.7366],
                        [41.5493, 92.3655], [70.7299, 92.2041]], dtype=np.float32)


@dataclass
class Face:
    bbox: np.ndarray            # x1,y1,x2,y2 in the coordinates of the analysed image
    score: float
    kps: np.ndarray             # 5x2
    embedding: np.ndarray | None = None
    quality: float = 0.0
    blur: float = 0.0
    yaw: float = 0.0
    roll: float = 0.0
    size_px: float = 0.0
    extra: dict = field(default_factory=dict)


def _nms(dets: np.ndarray, thresh: float) -> list[int]:
    x1, y1, x2, y2, scores = dets[:, 0], dets[:, 1], dets[:, 2], dets[:, 3], dets[:, 4]
    areas = (x2 - x1 + 1) * (y2 - y1 + 1)
    order = scores.argsort()[::-1]
    keep = []
    while order.size > 0:
        i = order[0]
        keep.append(int(i))
        xx1 = np.maximum(x1[i], x1[order[1:]])
        yy1 = np.maximum(y1[i], y1[order[1:]])
        xx2 = np.minimum(x2[i], x2[order[1:]])
        yy2 = np.minimum(y2[i], y2[order[1:]])
        w = np.maximum(0.0, xx2 - xx1 + 1)
        h = np.maximum(0.0, yy2 - yy1 + 1)
        inter = w * h
        ovr = inter / (areas[i] + areas[order[1:]] - inter)
        order = order[np.where(ovr <= thresh)[0] + 1]
    return keep


def _make_session(path: Path, providers: list[str], threads: int, detector_size: int | None = None) -> ort.InferenceSession:
    so = ort.SessionOptions()
    so.intra_op_num_threads = threads
    so.inter_op_num_threads = 1
    so.graph_optimization_level = ort.GraphOptimizationLevel.ORT_ENABLE_ALL
    so.log_severity_level = 3
    if detector_size is not None:
        # The shipped SCRFD model names both dynamic spatial input dimensions "?".
        so.add_free_dimension_override_by_name("?", detector_size)
    return ort.InferenceSession(str(path), sess_options=so, providers=providers)


class _Model:
    """ONNX session that falls back to CPU for good if the accelerator (CoreML) fails on an input.

    CoreML compiles static shapes; some inputs (e.g. a different face-batch size) make it throw
    "GetStaticOutputShape" errors. Those images used to be marked failed - now they run on CPU.
    """

    def __init__(self, path: Path, providers: list[str], threads: int, detector_size: int | None = None):
        self.path, self.threads = path, threads
        self.detector_size = detector_size
        self.session = _make_session(path, providers, threads, detector_size)
        self.accelerated = providers[0] != "CPUExecutionProvider"

    def run(self, names, feeds):
        try:
            return self.session.run(names, feeds)
        except Exception:
            if not self.accelerated:
                raise
            log.warning("accelerated inference failed for %s; switching this model to CPU", self.path.name, exc_info=True)
            self.session = _make_session(self.path, ["CPUExecutionProvider"], self.threads, self.detector_size)
            self.accelerated = False
            return self.session.run(names, feeds)


class SCRFD:
    def __init__(self, path: Path, providers: list[str], threads: int = 4, input_size: int = 640):
        self.providers = providers
        self.model = _Model(path, providers, threads, input_size)
        self.input_name = self.model.session.get_inputs()[0].name
        self.output_names = [o.name for o in self.model.session.get_outputs()]
        self.strides = [8, 16, 32]
        self.num_anchors = 2
        self._centers: dict = {}
        self._detail = None

    def detect(self, img_bgr: np.ndarray, thresh: float = 0.5, input_size: int = 640,
               nms_thresh: float = 0.4) -> tuple[np.ndarray, np.ndarray]:
        h, w = img_bgr.shape[:2]
        im_ratio = h / w
        if im_ratio > 1:
            new_h, new_w = input_size, int(input_size / im_ratio)
        else:
            new_w, new_h = input_size, int(input_size * im_ratio)
        new_w, new_h = max(1, new_w), max(1, new_h)
        scale = np.array([new_w / w, new_h / h], dtype=np.float32)
        resized = cv2.resize(img_bgr, (new_w, new_h))
        det_img = np.zeros((input_size, input_size, 3), dtype=np.uint8)
        det_img[:new_h, :new_w, :] = resized
        blob = cv2.dnn.blobFromImage(det_img, 1.0 / 128, (input_size, input_size), (127.5, 127.5, 127.5), swapRB=True)
        if input_size != self.model.detector_size:
            self.model = _Model(self.model.path, self.providers, self.model.threads, input_size)
        outs = self.model.run(self.output_names, {self.input_name: blob})
        scores_l, boxes_l, kps_l = [], [], []
        fmc = len(self.strides)
        for idx, stride in enumerate(self.strides):
            scores = outs[idx].reshape(-1)
            bbox_preds = outs[idx + fmc].reshape(-1, 4) * stride
            kps_preds = outs[idx + fmc * 2].reshape(-1, 10) * stride
            fh, fw = input_size // stride, input_size // stride
            key = (fh, fw, stride)
            centers = self._centers.get(key)
            if centers is None:
                centers = np.stack(np.mgrid[:fh, :fw][::-1], axis=-1).astype(np.float32)
                centers = (centers * stride).reshape(-1, 2)
                centers = np.stack([centers] * self.num_anchors, axis=1).reshape(-1, 2)
                self._centers[key] = centers
            pos = np.where(scores >= thresh)[0]
            if pos.size == 0:
                continue
            c = centers[pos]
            b = bbox_preds[pos]
            boxes = np.stack([c[:, 0] - b[:, 0], c[:, 1] - b[:, 1], c[:, 0] + b[:, 2], c[:, 1] + b[:, 3]], axis=-1)
            k = kps_preds[pos]
            kps = np.empty((len(pos), 5, 2), dtype=np.float32)
            kps[:, :, 0] = c[:, 0:1] + k[:, 0::2]
            kps[:, :, 1] = c[:, 1:2] + k[:, 1::2]
            scores_l.append(scores[pos])
            boxes_l.append((boxes.reshape(-1, 2, 2) / scale).reshape(-1, 4))
            kps_l.append(kps / scale)
        if not scores_l:
            return np.zeros((0, 5), np.float32), np.zeros((0, 5, 2), np.float32)
        scores = np.concatenate(scores_l)
        boxes = np.concatenate(boxes_l)
        kps = np.concatenate(kps_l)
        order = scores.argsort()[::-1]
        dets = np.hstack([boxes, scores[:, None]]).astype(np.float32)[order]
        kps = kps[order]
        dets[:, :4:2] = np.clip(dets[:, :4:2], 0, w)
        dets[:, 1:4:2] = np.clip(dets[:, 1:4:2], 0, h)
        valid = (dets[:, 2] > dets[:, 0]) & (dets[:, 3] > dets[:, 1])
        dets, kps = dets[valid], kps[valid]
        keep = _nms(dets, nms_thresh)
        return dets[keep], kps[keep]

    def detect_photo(self, img: np.ndarray, thresh: float, input_size: int) -> tuple[np.ndarray, np.ndarray]:
        h, w = img.shape[:2]
        if input_size != 640 or max(h, w) < FACE_DETAIL_MIN_SIDE:
            return self.detect(img, thresh, input_size)

        # Weak candidates can trigger a closer look, but still have to pass the chosen threshold.
        candidates, landmarks = self.detect(img, min(thresh, 0.35), input_size)
        confident = candidates[:, 4] >= thresh
        dets, kps = candidates[confident], landmarks[confident]
        sides = np.min(candidates[:, 2:4] - candidates[:, :2], axis=1)
        if len(dets) < 2 and not np.any(sides < 0.12 * max(h, w)):
            return dets, kps

        if self._detail is None:
            self._detail = SCRFD(self.model.path, self.providers, self.model.threads, 1280)
        detail, detail_points = self._detail.detect(img, thresh, 1280)
        detected = np.concatenate((dets, detail))
        priorities = detected.copy()
        priorities[:len(dets), 4] += 1  # Keep the first pass's boxes for faces it already found.
        keep = _nms(priorities, 0.4)
        return detected[keep], np.concatenate((kps, detail_points))[keep]


class ArcFace:
    def __init__(self, path: Path, providers: list[str], threads: int = 4):
        self.model = _Model(path, providers, threads)
        self.session = self.model.session
        self.input_name = self.session.get_inputs()[0].name
        self.output_name = self.session.get_outputs()[0].name

    def embed(self, aligned: list[np.ndarray]) -> np.ndarray:
        if not aligned:
            return np.zeros((0, EMBED_DIM), np.float32)
        blob = cv2.dnn.blobFromImages(aligned, 1.0 / 127.5, (112, 112), (127.5, 127.5, 127.5), swapRB=True)
        if self.model.accelerated:
            # CoreML handles a fixed batch of 1 reliably; variable batch sizes are what crashed it
            out = np.vstack([self.model.run([self.output_name], {self.input_name: blob[i:i + 1]})[0]
                             for i in range(len(blob))]).astype(np.float32)
        else:
            out = self.model.run([self.output_name], {self.input_name: blob})[0].astype(np.float32)
        out /= np.linalg.norm(out, axis=1, keepdims=True) + 1e-12
        return out


def align_face(img_bgr: np.ndarray, kps: np.ndarray) -> np.ndarray:
    M, _ = cv2.estimateAffinePartial2D(kps.astype(np.float32), ARCFACE_DST, method=cv2.LMEDS)
    if M is None:
        raise ValueError("alignment failed")
    return cv2.warpAffine(img_bgr, M, (112, 112), borderValue=0.0)


def assess_quality(aligned: np.ndarray, kps: np.ndarray, bbox: np.ndarray, det_score: float,
                   scale_to_original: float) -> dict:
    """Heuristic face quality from blur, size, pose and detector confidence (0..1)."""
    gray = cv2.cvtColor(aligned, cv2.COLOR_BGR2GRAY)
    blur = float(cv2.Laplacian(gray, cv2.CV_64F).var())
    le, re, nose = kps[0], kps[1], kps[2]
    eye_vec = re - le
    eye_dist = float(np.linalg.norm(eye_vec)) + 1e-6
    roll = math.degrees(math.atan2(float(eye_vec[1]), float(eye_vec[0])))
    # yaw: horizontal offset of the nose from the eye midpoint, in units of inter-ocular distance,
    # measured along the eye axis so roll does not leak into yaw.
    mid = (le + re) / 2.0
    u = eye_vec / eye_dist
    off = float(np.dot(nose - mid, u)) / eye_dist
    yaw = math.degrees(math.asin(max(-1.0, min(1.0, off * 2.0))))
    w = float(bbox[2] - bbox[0]) * scale_to_original
    h = float(bbox[3] - bbox[1]) * scale_to_original
    size_px = min(w, h)
    size_s = min(1.0, max(0.0, (size_px - 32) / (112 - 32)))
    blur_s = min(1.0, max(0.0, (math.log10(blur + 1) - 1.3) / (2.6 - 1.3)))  # ~20 -> 0, ~400 -> 1
    pose_s = max(0.0, 1.0 - max(0.0, abs(yaw) - 15) / 45.0)
    det_s = min(1.0, max(0.0, (det_score - 0.5) / 0.35))
    quality = (0.4 + 0.6 * det_s) * (0.25 + 0.75 * size_s) * (0.25 + 0.75 * blur_s) * (0.25 + 0.75 * pose_s)
    return {"quality": round(float(quality), 4), "blur": round(blur, 2), "yaw": round(yaw, 1),
            "roll": round(roll, 1), "size_px": round(size_px, 1)}


class FaceEngine:
    """Thread-safe wrapper; one instance per process."""

    def __init__(self, models_dir: Path, provider: str = "auto", threads: int = 4, detector_size: int = 640):
        det = models_dir / DETECTOR_FILE
        emb = models_dir / EMBEDDER_FILE
        if not det.exists() or not emb.exists():
            raise FileNotFoundError(f"face models missing in {models_dir}; run scripts/download_models.py")
        avail = ort.get_available_providers()
        if provider == "coreml" and "CoreMLExecutionProvider" in avail:
            providers = ["CoreMLExecutionProvider", "CPUExecutionProvider"]
        else:
            providers = ["CPUExecutionProvider"]
        self.providers = providers
        self.detector = SCRFD(det, providers, threads, detector_size)
        self.embedder = ArcFace(emb, providers, threads)
        self.lock = threading.Lock()

    def analyze(self, img_bgr: np.ndarray, scale_to_original: float = 1.0, det_thresh: float = 0.5,
                input_size: int = 640, min_face_px: float = 20) -> list[Face]:
        with self.lock:
            dets, kpss = self.detector.detect_photo(img_bgr, thresh=det_thresh, input_size=input_size)
            faces: list[Face] = []
            aligned = []
            for d, k in zip(dets, kpss):
                bbox = d[:4]
                if min(bbox[2] - bbox[0], bbox[3] - bbox[1]) * scale_to_original < min_face_px:
                    continue
                try:
                    a = align_face(img_bgr, k)
                except ValueError:
                    continue
                q = assess_quality(a, k, bbox, float(d[4]), scale_to_original)
                f = Face(bbox=bbox * scale_to_original, score=float(d[4]), kps=k * scale_to_original, **q)
                faces.append(f)
                aligned.append(a)
            embs = self.embedder.embed(aligned)
            for f, e in zip(faces, embs):
                f.embedding = e
            return faces


def face_to_row(f: Face) -> dict:
    return {
        "x1": float(f.bbox[0]), "y1": float(f.bbox[1]), "x2": float(f.bbox[2]), "y2": float(f.bbox[3]),
        "det_score": round(f.score, 4), "landmarks": json.dumps(np.round(f.kps, 1).tolist()),
        "quality": f.quality, "blur": f.blur, "yaw": f.yaw, "roll": f.roll, "size_px": f.size_px,
    }
