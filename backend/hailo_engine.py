from pathlib import Path
from typing import Any, Dict, List, Optional

import cv2
import numpy as np

try:
    from hailo_platform import (
        ConfigureParams,
        FormatType,
        HEF,
        HailoStreamInterface,
        InferVStreams,
        InputVStreamParams,
        OutputVStreamParams,
        VDevice,
    )

    HAILO_AVAILABLE = True
except ImportError:
    HAILO_AVAILABLE = False


class HailoModelRunner:
    """Lightweight wrapper to load and run .hef models on Hailo-8/8L NPU."""

    def __init__(self, hef_path: Path) -> None:
        self.hef_path = hef_path
        if not HAILO_AVAILABLE:
            raise RuntimeError(
                "hailo_platform is not installed. Run on Raspberry Pi 5 with hailo-all."
            )
        self.hef = HEF(str(hef_path))
        self.vdevice = VDevice()
        configure_params = ConfigureParams.create_from_hef(
            hef=self.hef, interface=HailoStreamInterface.PCIe
        )
        self.network_groups = self.vdevice.configure(self.hef, configure_params)
        self.network_group = self.network_groups[0]
        self.input_vstreams_params = InputVStreamParams.make(
            self.network_group, format_type=FormatType.UINT8
        )
        self.output_vstreams_params = OutputVStreamParams.make(
            self.network_group, format_type=FormatType.FLOAT32
        )
        self.input_info = self.hef.get_input_vstream_infos()[0]

    def infer(self, frame_bgr: np.ndarray) -> Dict[str, Any]:
        _, h, w, _ = (1, *self.input_info.shape)
        resized = cv2.resize(frame_bgr, (w, h))
        rgb = cv2.cvtColor(resized, cv2.COLOR_BGR2RGB)
        input_data = {self.input_info.name: np.expand_dims(rgb, axis=0)}

        with self.network_group.activate():
            with InferVStreams(
                self.network_group,
                self.input_vstreams_params,
                self.output_vstreams_params,
            ) as infer_pipeline:
                return infer_pipeline.infer(input_data)

    def detect_with_conf(
        self, frame_bgr: np.ndarray, conf_thresh: float = 0.4, class_id: Optional[int] = None
    ) -> List[tuple]:
        """Run inference and return [(x1, y1, x2, y2, conf), ...] in frame pixel coordinates."""
        orig_h, orig_w = frame_bgr.shape[:2]
        raw_out = self.infer(frame_bgr)
        boxes: List[tuple] = []
        for out in raw_out.values():
            arr = np.asarray(out)
            if arr.ndim == 4:
                arr = arr[0]
            if arr.ndim == 3:
                for cls_idx, cls_dets in enumerate(arr):
                    if class_id is not None and cls_idx != class_id:
                        continue
                    dets = cls_dets.T if cls_dets.shape[0] == 5 and cls_dets.shape[1] != 5 else cls_dets
                    for det in dets:
                        if len(det) >= 5 and float(det[4]) >= conf_thresh:
                            y1, x1, y2, x2, conf = (
                                float(det[0]),
                                float(det[1]),
                                float(det[2]),
                                float(det[3]),
                                float(det[4]),
                            )
                            boxes.append((
                                int(x1 * orig_w),
                                int(y1 * orig_h),
                                int(x2 * orig_w),
                                int(y2 * orig_h),
                                conf,
                            ))
        return boxes

    def detect(
        self, frame_bgr: np.ndarray, conf_thresh: float = 0.4, class_id: Optional[int] = None
    ) -> List[tuple]:
        """Run inference and return [(x1, y1, x2, y2), ...] in frame pixel coordinates."""
        return [
            (x1, y1, x2, y2)
            for (x1, y1, x2, y2, _) in self.detect_with_conf(frame_bgr, conf_thresh, class_id)
        ]
