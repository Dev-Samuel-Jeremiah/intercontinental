"""
safety/faces.py
───────────────
Face matching for the staff clock-in selfie, done on the school's own server with OpenCV's free models
(YuNet finds the face, SFace describes it). No photo is sent anywhere else.

A face is reduced to 128 numbers; two photos of the same person score close to 1, different people close to
0. OpenCV's recommended line between them is 0.363.
"""
import threading

import numpy as np
from django.conf import settings

DETECTOR = 'face_detection_yunet_2023mar.onnx'
RECOGNISER = 'face_recognition_sface_2021dec.onnx'
MODELS = {
    DETECTOR: ('https://github.com/opencv/opencv_zoo/raw/main/models/face_detection_yunet/'
               'face_detection_yunet_2023mar.onnx',
               '8f2383e4dd3cfbb4553ea8718107fc0423210dc964f9f4280604804ed2552fa4'),
    RECOGNISER: ('https://github.com/opencv/opencv_zoo/raw/main/models/face_recognition_sface/'
                 'face_recognition_sface_2021dec.onnx',
                 '0ba9fbfa01b5270c96627c4ef784da859931e02f04419c829e83484087c34e79'),
}
MATCH_AT = 0.363            # OpenCV's recommended threshold for SFace (cosine similarity)
MAX_SIDE = 720              # photos are made smaller before looking for a face (faster, just as accurate)

_lock = threading.Lock()
_engine = None


class FaceError(ValueError):
    pass


def _paths():
    base = settings.FACE_MODEL_DIR
    return base / DETECTOR, base / RECOGNISER


def available():
    """Is face matching set up on this server (OpenCV installed and the two models downloaded)?"""
    try:
        import cv2  # noqa: F401
    except ImportError:
        return False
    return all(p.exists() and p.stat().st_size > 1000 for p in _paths())


def _load():
    global _engine
    if _engine is None:
        with _lock:
            if _engine is None:
                import cv2
                det_path, rec_path = _paths()
                detector = cv2.FaceDetectorYN.create(str(det_path), '', (320, 320), 0.8)
                recogniser = cv2.FaceRecognizerSF.create(str(rec_path), '')
                _engine = (detector, recogniser)
    return _engine


def embedding(image_bytes):
    """The face description (128 numbers, float32) of the largest face in the photo."""
    import cv2
    data = np.frombuffer(image_bytes, dtype=np.uint8)
    img = cv2.imdecode(data, cv2.IMREAD_COLOR)
    if img is None:
        raise FaceError('That photo could not be read. Take it again.')
    h, w = img.shape[:2]
    scale = MAX_SIDE / max(h, w)
    if scale < 1:
        img = cv2.resize(img, (int(w * scale), int(h * scale)))
        h, w = img.shape[:2]
    detector, recogniser = _load()
    with _lock:                                             # OpenCV's models are not safe to share between threads
        detector.setInputSize((w, h))
        _, faces = detector.detect(img)
        if faces is None or len(faces) == 0:
            raise FaceError('We could not see a face in the photo. Look straight at the camera in good light and '
                            'try again.')
        face = max(faces, key=lambda f: f[2] * f[3])
        if face[2] < 40 or face[3] < 40:
            raise FaceError('Your face is too small in the photo. Hold the phone closer and try again.')
        feature = recogniser.feature(recogniser.alignCrop(img, face))
    return np.asarray(feature, dtype=np.float32).reshape(-1)


def similarity(a, b):
    """Cosine similarity of two face descriptions: about 1 for the same person, about 0 for different people."""
    a = np.asarray(a, dtype=np.float32).reshape(-1)
    b = np.asarray(b, dtype=np.float32).reshape(-1)
    denom = float(np.linalg.norm(a) * np.linalg.norm(b))
    return float(np.dot(a, b) / denom) if denom else 0.0


def to_bytes(vector):
    return np.asarray(vector, dtype=np.float32).tobytes()


def from_bytes(raw):
    return np.frombuffer(bytes(raw), dtype=np.float32)
