"""Lightweight CPU-optimized ONNX runtime implementation of Adobe TrustMark universal watermarking.

Replaces ~2GB PyTorch and TorchVision runtimes with a high-throughput, low-latency
ONNX runtime pipeline:
  - Encoder: FP16/FP32 float inference session (zero quantization noise)
  - Decoder: INT8 quantized session (22.8MB, high-efficiency CPU inference)
  - Error Correction: Pure-Python BCH_SUPER (40 payload bits, 56 ECC bits, up to 8 bit-flip corrections)
"""
from __future__ import annotations

import logging
import os
import threading
from pathlib import Path

import cv2
import numpy as np
import onnxruntime as ort
from PIL import Image

from app.security.trustmark_bch import DataLayer

log = logging.getLogger("cst.trustmark_onnx")

MODEL_DIR = Path(__file__).parent / "models"
ENCODER_MODEL_NAME = "encoder_Q.onnx"
DECODER_MODEL_NAME = "decoder_Q_int8.onnx"

CONCENTRATE_WM_REGION = 1.0
ASPECT_RATIO_LIM = 2.0
FEATHERING_RESIDUAL = 0.01


class TrustMarkONNX:
    """Adobe TrustMark watermarking engine backed by pre-baked ONNX Runtime models on CPU."""

    class Encoding:
        Undefined = -1
        BCH_SUPER = 0
        BCH_5 = 1
        BCH_4 = 2
        BCH_3 = 3

    def __init__(self, model_dir: Path | str | None = None, encoding_type: int = Encoding.BCH_SUPER,
                 secret_len: int = 100):
        self.model_dir = Path(model_dir) if model_dir else MODEL_DIR
        self.secret_len = secret_len
        self.enctyp = encoding_type
        self.ecc = DataLayer(secret_len, verbose=False, encoding_mode=encoding_type)

        enc_path = self.model_dir / ENCODER_MODEL_NAME
        dec_path = self.model_dir / DECODER_MODEL_NAME

        if not enc_path.exists():
            raise FileNotFoundError(f"TrustMark encoder model not found at {enc_path}. Model must be pre-baked in container.")
        if not dec_path.exists():
            raise FileNotFoundError(f"TrustMark decoder model not found at {dec_path}. Model must be pre-baked in container.")

        # Configure optimized CPU execution provider
        opts = ort.SessionOptions()
        opts.graph_optimization_level = ort.GraphOptimizationLevel.ORT_ENABLE_ALL
        opts.execution_mode = ort.ExecutionMode.ORT_SEQUENTIAL
        opts.inter_op_num_threads = 2
        opts.intra_op_num_threads = max(1, os.cpu_count() or 4)

        self.enc_session = ort.InferenceSession(str(enc_path), sess_options=opts, providers=["CPUExecutionProvider"])
        self.dec_session = ort.InferenceSession(str(dec_path), sess_options=opts, providers=["CPUExecutionProvider"])

        self.model_resolution_enc = 256
        self.model_resolution_dec = 256
        self.aspect_ratio_lim = ASPECT_RATIO_LIM
        self.concentrate_wm_region = CONCENTRATE_WM_REGION

    def get_the_image_for_processing(self, in_image: Image.Image) -> Image.Image:
        scale = self.concentrate_wm_region
        width, height = in_image.size
        aspect_ratio = max(width / height, height / width)

        if aspect_ratio > self.aspect_ratio_lim:
            square_size = min(width, height)
            scaled_size = int(square_size * scale)
            left = (width - scaled_size) // 2
            top = (height - scaled_size) // 2
            return in_image.crop((left, top, left + scaled_size, top + scaled_size))
        else:
            scaled_w = int(width * scale)
            scaled_h = int(height * scale)
            left = (width - scaled_w) // 2
            top = (height - scaled_h) // 2
            return in_image.crop((left, top, left + scaled_w, top + scaled_h))

    def paste_into_cover_in_place(self, wm_image: np.ndarray, out_im: np.ndarray, feather: bool = True) -> np.ndarray:
        """Paste the watermarked patch back into the full cover `out_im`, which is
        modified in place (no full-size copy) and returned. It must be a writable array
        the caller owns, e.g. np.array(image), not np.asarray(image)."""
        if not out_im.flags.writeable:
            raise ValueError("paste_into_cover_in_place needs a writable cover array")
        scale = self.concentrate_wm_region
        cover_h, cover_w, _ = out_im.shape
        aspect_ratio = max(cover_w / cover_h, cover_h / cover_w)

        if aspect_ratio > self.aspect_ratio_lim:
            square_size = min(cover_w, cover_h)
            scaled_size = int(square_size * scale)
            left = (cover_w - scaled_size) // 2
            top = (cover_h - scaled_size) // 2
            region_w = scaled_size
            region_h = scaled_size
        else:
            scaled_w = int(cover_w * scale)
            scaled_h = int(cover_h * scale)
            left = (cover_w - scaled_w) // 2
            top = (cover_h - scaled_h) // 2
            region_w = scaled_w
            region_h = scaled_h

        right = left + region_w
        bottom = top + region_h

        if feather:
            feather_size = int(min(region_w, region_h) * FEATHERING_RESIDUAL)
            feather_size = max(1, min(feather_size, 50))
            self.feather_paste(out_im, wm_image, (top, bottom, left, right), feather_size=feather_size)
        else:
            out_im[top:bottom, left:right, :] = wm_image

        return out_im

    @staticmethod
    def feather_paste(out_im: np.ndarray, wm_image: np.ndarray,
                      box: tuple[int, int, int, int], feather_size: int = 9) -> None:
        """Paste wm_image into out_im[top:bottom, left:right] (box) in place, blending a band
        feather_size wide at the edges with the cover pixels that were there. Only that band
        of the cover is saved first, not the whole image. Blended values are rounded."""
        top, bottom, left, right = box
        alpha_vals = [(i + 1) / feather_size for i in range(feather_size)]
        f = min(feather_size, (bottom - top), (right - left))
        top_rows = out_im[top:top + f, left:right].copy()
        bottom_rows = out_im[bottom - f:bottom, left:right].copy()
        left_cols = out_im[top:bottom, left:left + f].copy()
        right_cols = out_im[top:bottom, right - f:right].copy()
        out_im[top:bottom, left:right, :] = wm_image

        def blend(alpha: float, wm: np.ndarray, cover: np.ndarray) -> np.ndarray:
            return np.rint(alpha * wm + (1.0 - alpha) * cover)

        for i in range(f):
            alpha = alpha_vals[i]
            out_im[top + i, left:right] = blend(alpha, wm_image[i], top_rows[i])
            out_im[bottom - 1 - i, left:right] = blend(alpha, wm_image[-1 - i], bottom_rows[f - 1 - i])
            out_im[top:bottom, left + i] = blend(alpha, wm_image[:, i], left_cols[:, i])
            out_im[top:bottom, right - 1 - i] = blend(alpha, wm_image[:, -1 - i], right_cols[:, f - 1 - i])

    @staticmethod
    def _as_rgb(image: Image.Image) -> Image.Image:
        """8-bit RGB, which encode's arithmetic assumes. No copy when it already is."""
        return image if image.mode == "RGB" else image.convert("RGB")

    def _secret_tensor(self, string_secret: str, MODE: str) -> np.ndarray:
        """BCH-encoded payload bits as the encoder's float32 input."""
        encode = self.ecc.encode_binary if MODE == "binary" else self.ecc.encode_text
        return encode([string_secret]).astype(np.float32)

    def encode(self, in_cover_image: Image.Image, string_secret: str, MODE: str = "text",
               WM_STRENGTH: float = 1.0) -> Image.Image:
        """Embed payload into image using ONNX runtime and BCH forward error correction."""
        in_cover_image = self._as_rgb(in_cover_image)
        secret_tensor = self._secret_tensor(string_secret, MODE)

        cover_image = self.get_the_image_for_processing(in_cover_image)
        w, h = cover_image.size
        patch = cover_image.resize((self.model_resolution_enc, self.model_resolution_enc), Image.BILINEAR)

        # Normalize to float32 [1, 3, 256, 256] in range [-1.0, 1.0]
        cover_arr = (np.array(patch, dtype=np.float32).transpose(2, 0, 1)[None, ...] / 127.5 - 1.0).astype(np.float32)

        # Run ONNX encoder
        stego = self.enc_session.run(None, {"onnx::Concat_0": cover_arr, "onnx::Gemm_1": secret_tensor})[0]

        # Calculate residual watermark perturbation and zero out color shifts
        residual = np.clip(stego, -1.0, 1.0) - cover_arr
        residual_mean_c = residual.mean(axis=(2, 3), keepdims=True)
        residual = residual - residual_mean_c

        # Upscale residual to original patch dimensions using fast OpenCV bilinear interpolation
        stego_patch = cv2.resize(residual[0].transpose(1, 2, 0), (w, h), interpolation=cv2.INTER_LINEAR)

        # Add the scaled residual to the cover patch in [0, 255]. Same result as
        # clip(res * s + cover / 127.5 - 1, -1, 1) * 127.5 + 127.5, but done in place in the
        # one full-size float32 buffer: at 24 MP each such array is ~290 MB, and the
        # expression form made five of them.
        stego_patch *= 127.5 * WM_STRENGTH
        np.add(stego_patch, np.asarray(cover_image), out=stego_patch)
        np.clip(stego_patch, 0.0, 255.0, out=stego_patch)
        np.rint(stego_patch, out=stego_patch)  # round, don't truncate, when stored as uint8
        del cover_image

        # Feather blend back onto a writable uint8 copy of the cover, in place
        stego_final = self.paste_into_cover_in_place(stego_patch, np.array(in_cover_image))
        return Image.fromarray(stego_final)

    def decode(self, in_stego_image: Image.Image, MODE: str = "text", ROTATION: bool = False) -> tuple[str, bool, int]:
        """Decode payload bits and verify BCH forward error correction."""
        angles = [0, 90, 180, 270] if ROTATION else [0]
        transpose_map = {90: Image.ROTATE_90, 180: Image.ROTATE_180, 270: Image.ROTATE_270}

        for angle in angles:
            rotated = in_stego_image if angle == 0 else in_stego_image.transpose(transpose_map[angle])
            stego_crop = self.get_the_image_for_processing(rotated)
            stego_patch = stego_crop.resize((self.model_resolution_dec, self.model_resolution_dec), Image.BILINEAR)

            # Normalize to float32 [1, 3, 256, 256] in range [-1.0, 1.0]
            stego_arr = (np.array(stego_patch, dtype=np.float32).transpose(2, 0, 1)[None, ...] / 127.5 - 1.0).astype(np.float32)

            # Run ONNX decoder (~40ms on CPU)
            logits = self.dec_session.run(None, {"image": stego_arr})[0]
            bits = (logits > 0).astype(int)

            secret_pred, detected, version = self.ecc.decode_bitstream(bits, MODE=MODE)[0]
            if detected:
                return secret_pred, detected, version

        return "", False, -1


_GLOBAL_LOCK = threading.Lock()
_GLOBAL_DEEP_MODEL: TrustMarkONNX | None = None
_GLOBAL_DEEP_MODEL_TRIED: bool = False


def get_deep_model() -> TrustMarkONNX | None:
    """Lazy-initializes the lightweight ONNX runtime TrustMark engine."""
    global _GLOBAL_DEEP_MODEL, _GLOBAL_DEEP_MODEL_TRIED
    if _GLOBAL_DEEP_MODEL is not None:
        return _GLOBAL_DEEP_MODEL
    if _GLOBAL_DEEP_MODEL_TRIED:
        return None
    with _GLOBAL_LOCK:
        if _GLOBAL_DEEP_MODEL is not None:
            return _GLOBAL_DEEP_MODEL
        if _GLOBAL_DEEP_MODEL_TRIED:
            return None
        try:
            _GLOBAL_DEEP_MODEL = TrustMarkONNX(encoding_type=TrustMarkONNX.Encoding.BCH_SUPER)
        except Exception as e:
            log.warning("Could not initialize TrustMark ONNX engine: %s", e)
            _GLOBAL_DEEP_MODEL = None
        finally:
            _GLOBAL_DEEP_MODEL_TRIED = True
    return _GLOBAL_DEEP_MODEL
