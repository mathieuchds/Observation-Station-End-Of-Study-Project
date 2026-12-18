"""Géométrie angulaire du centrage de la caméra."""

from dataclasses import dataclass
from math import atan, cos, degrees, isfinite, radians, tan


TILT_MIN_DEG = -45.0
TILT_MAX_DEG = 45.0
MIN_TILT_COSINE = 0.2


def wrap_angle(angle):
    """Ramène un angle dans [-180°, 180°[."""
    return (angle + 180) % 360 - 180


def nearest_equivalent(angle, current, low=-360, high=360):
    """Choisit l'équivalent 360° atteignable le plus proche de la position physique."""
    candidates = [angle + turns * 360 for turns in range(-2, 3)
                  if low <= angle + turns * 360 <= high]
    if not candidates:
        raise ValueError("Aucun angle PAN équivalent dans les limites physiques.")
    return min(candidates, key=lambda candidate: abs(candidate - current))


def tilt_min(_pan):
    return TILT_MIN_DEG


def tilt_max(_pan):
    return TILT_MAX_DEG


def vertical_fov(horizontal_fov, width, height):
    """Déduit le FOV vertical d'un FOV horizontal et du ratio de l'image."""
    return degrees(2 * atan(tan(radians(horizontal_fov) / 2) * height / width))


@dataclass(frozen=True)
class TrackingTarget:
    pan: float
    tilt: float
    delta_pan: float
    delta_tilt: float
    tilt_clamped: bool


def tracking_target(*, pan, tilt, x, y, width, height, horizontal_fov,
                    gain=.75, deadband=.1, pan_sign=1, tilt_sign=1,
                    minimum_cosine=MIN_TILT_COSINE):
    """Convertit l'écart image en consignes angulaires absolues."""
    values = (pan, tilt, x, y, width, height, horizontal_fov, gain, deadband, minimum_cosine)
    if any(type(value) not in (int, float) or not isfinite(value) for value in values):
        raise ValueError("Paramètres géométriques invalides.")
    if width <= 0 or height <= 0 or not 0 < horizontal_fov < 180:
        raise ValueError("Dimensions d'image ou FOV invalides.")
    if not 0 < gain <= 1 or not 0 <= deadband < 1 or not 0 < minimum_cosine <= 1:
        raise ValueError("Gain, zone morte ou cosinus minimal invalide.")
    if pan_sign not in (-1, 1) or tilt_sign not in (-1, 1):
        raise ValueError("Le sens des axes doit valoir -1 ou 1.")

    dx = x - width / 2
    dy = y - height / 2
    if abs(dx) <= width * deadband / 2:
        dx = 0.0
    if abs(dy) <= height * deadband / 2:
        dy = 0.0

    horizontal_delta = pan_sign * (dx / width) * horizontal_fov
    cosine = max(abs(cos(radians(tilt))), minimum_cosine)
    delta_pan = gain * horizontal_delta / cosine
    delta_tilt = gain * tilt_sign * -(dy / height) * vertical_fov(horizontal_fov, width, height)
    pan_target = wrap_angle(pan + delta_pan)
    raw_tilt = tilt + delta_tilt
    low, high = tilt_min(pan_target), tilt_max(pan_target)
    tilt_target = max(low, min(high, raw_tilt))
    return TrackingTarget(pan_target, tilt_target, delta_pan, delta_tilt, tilt_target != raw_tilt)
