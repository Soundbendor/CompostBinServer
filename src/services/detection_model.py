import cv2
import numpy as np
from ultralytics import YOLO


class FoodWasteDetector:
    def __init__(self) -> None:
        self.model = self._load_local_model("best.pt")

    def _load_local_model(self, path: str) -> YOLO:
        return YOLO(path)

    def predict(self, img_path: str):
        # TODO: Verify save path
        img = cv2.imread(img_path)
        img = self._center_crop(img, 480, 480)
        img = self._scale_image(img)
        print("Image Processing Complete...")
        # TODO: Save Masks instances somehow
        return self.model.predict(img, save=True, save_txt=True, imgsz=640)

    def _center_crop(self, img, x, y) -> np.ndarray:
        h, w, *_ = img.shape
        # Identify center point
        c_x, c_y = int(w / 2), int(h / 2)
        # Compute distance from center to new image boundaries
        cw2, ch2 = int(x / 2), int(y / 2)
        # Make crop
        return img[c_y - ch2 : c_y + ch2, c_x - cw2 : c_x + cw2]

    def _scale_image(self, img) -> np.ndarray:
        return cv2.resize(img, (640, 640), interpolation=cv2.INTER_AREA)
