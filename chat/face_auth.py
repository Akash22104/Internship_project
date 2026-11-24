"""Face-only sign-in: identify which enrolled account a camera capture belongs to.

Every enrolled reference photo is turned into a Facenet512 embedding (cached per process).
A sign-in capture is embedded once and compared with all of them by cosine distance. The
closest account wins only if it is within DeepFace's verification threshold AND clearly
closer than any other account, so two similar-looking people never get each other's access.
"""

import logging
import math
import os
import tempfile
import threading
from pathlib import Path

logger = logging.getLogger(__name__)

MODEL_NAME = "Facenet512"
DETECTOR = "opencv"
# DeepFace's published cosine threshold for Facenet512 (deepface.modules.verification).
# Raise slightly (e.g. 0.35) if the right person is often rejected; lower it to be stricter.
MATCH_THRESHOLD = float(os.environ.get("FACE_MATCH_THRESHOLD", "0.30"))
# A runner-up within this distance of the best match makes the result ambiguous.
AMBIGUITY_MARGIN = 0.05
# A second detected face at least this fraction of the main face's width means two people.
SECOND_FACE_RATIO = 0.4


class FaceError(ValueError):
    """A capture that cannot be used: no face, several faces, or an unreadable image."""


_cache_lock = threading.Lock()
_reference_cache: dict[tuple[int, str], list[float]] = {}


def embed_image(path: str) -> list[float]:
    """Return the embedding of the single face in ``path``."""
    from deepface import DeepFace

    try:
        faces = DeepFace.represent(
            img_path=path,
            model_name=MODEL_NAME,
            detector_backend=DETECTOR,
            enforce_detection=True,
            align=True,
        )
    except ValueError as exc:
        # DeepFace also raises ValueError for setup faults (e.g. OpenCV's cascade files missing);
        # only its "Face could not be detected" error means the photo is the problem.
        if "could not be detected" not in str(exc):
            raise
        raise FaceError("No face was detected. Face the camera in good lighting and try again.") from exc
    # OpenCV often reports tiny false "faces" in the background, so use the largest face and
    # refuse only when a second face is comparably large (another person in the frame).
    faces = sorted(faces, key=lambda face: face["facial_area"]["w"] * face["facial_area"]["h"], reverse=True)
    if len(faces) > 1 and faces[1]["facial_area"]["w"] >= SECOND_FACE_RATIO * faces[0]["facial_area"]["w"]:
        raise FaceError("Make sure only your face is in view, then try again.")
    return list(faces[0]["embedding"])


def embed_bytes(image_data: bytes, suffix: str = ".jpg") -> list[float]:
    with tempfile.NamedTemporaryFile(suffix=suffix) as handle:
        handle.write(image_data)
        handle.flush()
        return embed_image(handle.name)


def cosine_distance(a: list[float], b: list[float]) -> float:
    dot = sum(x * y for x, y in zip(a, b))
    norm = math.sqrt(sum(x * x for x in a)) * math.sqrt(sum(y * y for y in b))
    return 1.0 - dot / norm if norm else 1.0


def remember_reference(profile, embedding: list[float]) -> None:
    with _cache_lock:
        _reference_cache[(profile.pk, profile.reference_image.name)] = embedding


def forget_reference(profile) -> None:
    with _cache_lock:
        for key in [key for key in _reference_cache if key[0] == profile.pk]:
            del _reference_cache[key]


def _reference_embedding(profile) -> list[float] | None:
    key = (profile.pk, profile.reference_image.name)
    with _cache_lock:
        cached = _reference_cache.get(key)
    if cached is not None:
        return cached
    try:
        embedding = embed_image(profile.reference_image.path)
    except Exception:
        logger.warning("Face profile %s could not be embedded; skipping it", profile.pk, exc_info=True)
        return None
    with _cache_lock:
        _reference_cache[key] = embedding
    return embedding


def rank_matches(embedding: list[float], exclude_user_id: int | None = None) -> list[tuple[float, object]]:
    """[(distance, FaceProfile), ...] for active users, closest first."""
    from chat.models import FaceProfile

    profiles = FaceProfile.objects.select_related("user").filter(user__is_active=True)
    if exclude_user_id is not None:
        profiles = profiles.exclude(user_id=exclude_user_id)
    ranked = []
    for profile in profiles:
        reference = _reference_embedding(profile)
        if reference is not None:
            ranked.append((cosine_distance(embedding, reference), profile))
    ranked.sort(key=lambda pair: pair[0])
    return ranked


def identify(embedding: list[float]):
    """Return the matching user, or raise FaceError explaining why no one was signed in."""
    ranked = rank_matches(embedding)
    if not ranked or ranked[0][0] > MATCH_THRESHOLD:
        raise FaceError("This face doesn't match any enrolled account.")
    if len(ranked) > 1 and ranked[1][0] - ranked[0][0] < AMBIGUITY_MARGIN:
        raise FaceError("This face is too similar to more than one account. Please sign in with your password.")
    return ranked[0][1].user


def find_enrolled_duplicate(embedding: list[float], user_id: int | None = None):
    """The other account already enrolled with this face, if any."""
    ranked = rank_matches(embedding, exclude_user_id=user_id)
    if ranked and ranked[0][0] <= MATCH_THRESHOLD:
        return ranked[0][1].user
    return None


def suffix_for(capture) -> str:
    return Path(capture.name).suffix or ".jpg"
