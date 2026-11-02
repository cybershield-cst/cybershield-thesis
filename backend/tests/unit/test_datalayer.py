"""Unit tests for DataLayer and BCH error correction."""

import numpy as np
import pytest

from app.security.trustmark_bch.datalayer import (
    DataLayer,
    _bits_to_bytes,
    _pad_to_byte_boundary,
    random_string,
)


def test_pad_to_byte_boundary():
    assert _pad_to_byte_boundary("1010") == "10100000"
    assert _pad_to_byte_boundary("10101010") == "10101010"
    assert _pad_to_byte_boundary("") == ""


def test_bits_to_bytes():
    assert _bits_to_bytes("11111111") == b"\xff"
    assert _bits_to_bytes("00000000") == b"\x00"


def test_random_string():
    s = random_string(10)
    assert len(s) == 10
    assert s.isalnum()


@pytest.mark.parametrize("mode,expected_cap,expected_name", [
    (0, 40, "BCH_SUPER"),
    (1, 61, "BCH_5"),
    (2, 68, "BCH_4"),
    (3, 75, "BCH_3"),
])
def test_schema_info_and_capacity(mode, expected_cap, expected_name):
    dl = DataLayer(100, verbose=False, encoding_mode=mode)
    assert dl.schemaCapacity(mode) == expected_cap
    assert dl.schemaInfo(mode) == expected_name


def test_unknown_schema():
    dl = DataLayer(100, verbose=False, encoding_mode=0)
    assert dl.schemaCapacity(99) == 0
    assert dl.schemaInfo(99) == "Unknown"


def test_encode_and_decode_text_roundtrip():
    dl = DataLayer(100, verbose=False, encoding_mode=1)
    text = ["TEST"]
    encoded = dl.encode_text(text)
    assert isinstance(encoded, np.ndarray)
    assert encoded.shape == (1, 100)

    decoded = dl.decode_text(encoded)
    assert len(decoded) == 1
    # text, is_success, version
    decoded_text, is_success, version = decoded[0]
    assert is_success is True
    assert version == 1
    assert "TEST" in decoded_text


def test_encode_and_decode_binary_roundtrip():
    dl = DataLayer(100, verbose=False, encoding_mode=0)
    # Mode 0 capacity is 40 bits
    payload = "1010101010101010101010101010101010101010"
    encoded = dl.encode_binary([payload])
    assert encoded.shape == (1, 100)

    decoded = dl.decode_binary(encoded)
    res_payload, is_success, version = decoded[0]
    assert is_success is True
    assert version == 0
    assert res_payload == payload


def test_error_correction_within_budget():
    dl = DataLayer(100, verbose=False, encoding_mode=1)  # 5 bitflips allowed
    payload = "1" * 61
    encoded = dl.encode_binary([payload])
    corrupted = encoded.copy()
    # Flip 3 bits
    for bit in [5, 12, 20]:
        corrupted[0][bit] = 1.0 - corrupted[0][bit]

    decoded = dl.decode_binary(corrupted)
    res_payload, is_success, version = decoded[0]
    assert is_success is True
    assert res_payload == payload


def test_invalid_packet_dimensions():
    dl = DataLayer(100, verbose=False, encoding_mode=1)
    with pytest.raises(ValueError, match="Expected 2D array"):
        dl.decode_text(np.array([1, 0, 1]))

    with pytest.raises(ValueError, match="Expected 1D array"):
        dl._decode_text(np.zeros((2, 2)))


def test_invalid_packet_length_in_split():
    dl = DataLayer(100, verbose=False, encoding_mode=1)
    bitflips, data, ecc, decoder, version = dl.raw_payload_split(np.zeros(50))
    assert bitflips == -1
    assert decoder is None
