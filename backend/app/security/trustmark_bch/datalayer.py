# ruff: noqa
# Copyright 2023 Adobe
# All Rights Reserved.

# NOTICE: Adobe permits you to use, modify, and distribute this file in
# accordance with the terms of the Adobe license agreement accompanying
# it.

import secrets
import uuid
from copy import deepcopy

import numpy as np

if __name__ == "__main__":
    from bchecc import BCH, get_bch
else:
    from .bchecc import BCH, get_bch

BCH_POLYNOMIAL = 137

SCHEMA_DEFINITIONS = {
    0: {
        "name": "BCH_SUPER",
        "capacity": 40,
        "bitflips": 8,
        "ecc_decoder_idx": 5,
        "payload_slice": (0, 40),
        "ecc_slice": (40, 96),
    },
    1: {
        "name": "BCH_5",
        "capacity": 61,
        "bitflips": 5,
        "ecc_decoder_idx": 1,
        "payload_slice": (0, 61),
        "ecc_slice": (61, 96),
    },
    2: {
        "name": "BCH_4",
        "capacity": 68,
        "bitflips": 4,
        "ecc_decoder_idx": 2,
        "payload_slice": (0, 68),
        "ecc_slice": (68, 96),
    },
    3: {
        "name": "BCH_3",
        "capacity": 75,
        "bitflips": 3,
        "ecc_decoder_idx": 3,
        "payload_slice": (0, 75),
        "ecc_slice": (75, 96),
    },
}

BCH_MODE_T = {1: 5, 2: 4, 3: 3}


def _pad_to_byte_boundary(bit_str: str) -> str:
    remainder = len(bit_str) % 8
    pad_len = (8 - remainder) % 8
    return bit_str + ("0" * pad_len)


def _bits_to_bytes(bit_str: str) -> bytes:
    padded = _pad_to_byte_boundary(bit_str)
    return bytes(int(padded[i : i + 8], 2) for i in range(0, len(padded), 8))


def _attempt_bch_decode(bch_decoder, data: bytearray, ecc: bytearray) -> int:
    if len(ecc) == bch_decoder.get_ecc_bytes():
        return bch_decoder.decode(data, ecc)
    return -1


class DataLayer:
    def __init__(self, payload_len, verbose=True, encoding_mode=0, **kw_args):
        self.bch_encoder = self.buildBCH(encoding_mode)
        self.encoding_mode = encoding_mode
        self.versionbits = 4

        self.bch_decoders = dict()
        for i in range(0, 7):
            self.bch_decoders[i] = self.buildBCH(i)
        self.payload_len = payload_len  # in bits

    def schemaInfo(self, version):
        return SCHEMA_DEFINITIONS.get(version, {}).get("name", "Unknown")

    def schemaCapacity(self, version):
        return SCHEMA_DEFINITIONS.get(version, {}).get("capacity", 0)

    def buildBCH(self, encoding_mode):
        t = BCH_MODE_T.get(encoding_mode, 8)
        return get_bch(t, BCH_POLYNOMIAL)

    def raw_payload_split(self, packet):
        if len(packet) != 100:
            return (-1, "", "", None, -1)
        bit_str = "".join(str(int(bit)) for bit in packet)
        wm_version = int(bit_str[-(self.versionbits - 2) :], 2)

        schema = SCHEMA_DEFINITIONS.get(wm_version)
        if not schema:
            return (-1, "", "", None, wm_version)

        start_d, end_d = schema["payload_slice"]
        start_e, end_e = schema["ecc_slice"]
        data = bit_str[start_d:end_d]
        ecc = bit_str[start_e:end_e]
        decoder = self.bch_decoders.get(schema["ecc_decoder_idx"])
        bitflips = decoder.ECCstate.t if decoder else schema["bitflips"]

        return (bitflips, data, ecc, decoder, wm_version)

    def encode_text(self, text: list[str]):
        return np.array([self._encode_text(t) for t in text])

    def encode_binary(self, text: list[str]):
        return np.array([self._encode_binary(t) for t in text])

    def _encode_binary(self, strbin):
        return self.process_encode(str(strbin))

    def _encode_text(self, text: str):
        data = self.encode_text_ascii(text)  # bytearray
        packet_d = "".join(format(x, "08b") for x in data)
        return self.process_encode(packet_d)

    def _encode_ecc(self, packet_d: str, ecc_bitcount: int) -> str:
        padded_data = bytearray(_bits_to_bytes(packet_d))
        ecc = self.bch_encoder.encode(padded_data)
        packet_e = "".join(format(x, "08b") for x in ecc)[0:ecc_bitcount]
        if self.encoding_mode == 0:
            packet_e = _pad_to_byte_boundary(packet_e)
        return packet_e

    def process_encode(self, packet_d: str):
        if self.payload_len != 100:
            raise ValueError(f"Unsupported payload length {self.payload_len}; raw_payload_split requires 100-bit packets")

        ecc_bitcount = self.bch_encoder.get_ecc_bits()
        data_bitcount = self.payload_len - ecc_bitcount - self.versionbits

        trimmed_d = packet_d[0:data_bitcount].ljust(data_bitcount, "0")
        packet_e = self._encode_ecc(trimmed_d, ecc_bitcount)
        packet_v = format(self.encoding_mode, "04b")

        packet_str = trimmed_d + packet_e + packet_v
        if len(packet_str) != self.payload_len:
            raise ValueError("Error! Could not form complete packet")

        return np.array([int(x) for x in packet_str], dtype=np.float32)

    def decode_bitstream(self, data: np.ndarray, MODE="text"):
        if len(data.shape) != 2:
            raise ValueError(f"Expected 2D array, got shape {data.shape}")
        return [self._decode_text(d, MODE) for d in data]

    def decode_text(self, data: np.ndarray):
        if len(data.shape) != 2:
            raise ValueError(f"Expected 2D array, got shape {data.shape}")
        return [self._decode_text(d, "text") for d in data]

    def decode_binary(self, data: np.ndarray):
        if len(data.shape) != 2:
            raise ValueError(f"Expected 2D array, got shape {data.shape}")
        return [self._decode_text(d, "binary") for d in data]

    def _format_decoded_output(self, data: bytearray, version: int, mode: str) -> str:
        if mode == "text":
            return self.decode_text_ascii(data).rstrip("\x00").strip()
        dataasc = "".join(format(x, "08b") for x in data)
        return dataasc[0 : self.schemaCapacity(version)]

    def _decode_text(self, packet: np.ndarray, MODE="text"):
        if len(packet.shape) != 1:
            raise ValueError(f"Expected 1D array, got shape {packet.shape}")

        bitflips, packet_d, packet_e, bch_decoder, version = self.raw_payload_split(packet)
        if bitflips == -1 or bch_decoder is None:
            return "", False, version

        data = bytearray(_bits_to_bytes(packet_d))
        ecc = bytearray(_bits_to_bytes(packet_e))
        data_fallback = deepcopy(data)

        bitflips = _attempt_bch_decode(bch_decoder, data, ecc)
        is_success = bitflips != -1
        active_data = data if is_success else data_fallback

        decoded_str = self._format_decoded_output(active_data, version, MODE)
        return decoded_str, is_success, version

    def encode_text_ascii(self, text: str):
        # encode text to 7-bit ascii
        # input: text, str
        # output: encoded text, bytearray
        text_int7 = [ord(t) & 127 for t in text]
        text_bitstr = "".join(format(t, "07b") for t in text_int7)
        if len(text_bitstr) % 8 != 0:
            text_bitstr = text_bitstr + "0" * (8 - len(text_bitstr) % 8)
        text_int8 = [int(text_bitstr[i : i + 8], 2) for i in range(0, len(text_bitstr), 8)]
        return bytearray(text_int8)

    def decode_text_ascii(self, text: bytearray):
        # decode text from 7-bit ascii
        # input: text, bytearray
        # output: decoded text, str
        text_bitstr = "".join(format(t, "08b") for t in text)  # bit string
        text_int7 = [int(text_bitstr[i : i + 7], 2) for i in range(0, len(text_bitstr), 7)]
        text_bytes = bytes(text_int7)
        return text_bytes.decode("utf-8")


def random_string(string_length=7):
    rand_uuid = str(uuid.uuid4()).upper().replace("-", "")
    return rand_uuid[0:string_length]


def _simulate_corruption_trial(mode: int) -> bool:
    d_layer = DataLayer(100, False, mode)
    nbit = d_layer.schemaCapacity(mode)
    string_secret = "".join(secrets.choice(["0", "1"]) for _ in range(nbit))
    wmpayload = d_layer.encode_binary([string_secret])
    max_t = d_layer.bch_encoder.ECCstate.t
    bitflips = secrets.randbelow(max_t + 1)
    max_idx = max(len(wmpayload[0]) - 5, 1)
    corrupt_bits = [secrets.randbelow(max_idx) for _ in range(bitflips)]
    for b in corrupt_bits:
        wmpayload[0][b] = 1 - wmpayload[0][b]
    secret_pred, detected, version = d_layer.decode_bitstream(wmpayload, MODE="binary")[0]
    return string_secret == secret_pred


def main():
    for _ in range(100):
        mode = secrets.randbelow(4)
        if not _simulate_corruption_trial(mode):
            print("STOP - MISMATCH!")
            quit()
