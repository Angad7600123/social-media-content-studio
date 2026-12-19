"""Local analysis of explicitly supplied preview images."""
from pathlib import Path
import cv2


def analyse_preview(path):
    image = cv2.imread(str(Path(path)), cv2.IMREAD_COLOR)
    if image is None:
        raise ValueError('Unable to read preview')
    height, width = image.shape[:2]
    grey = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
    sharpness = float(cv2.Laplacian(grey, cv2.CV_64F).var())
    brightness = float(grey.mean())
    return {
        'width': width, 'height': height,
        'orientation': 'vertical' if height > width else 'horizontal' if width > height else 'square',
        'brightness': round(brightness, 2),
        'sharpness': round(sharpness, 2),
        'evidence': 'Measurements are from a preview and do not establish creative or personal value.',
    }
