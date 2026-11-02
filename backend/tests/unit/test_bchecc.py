"""Unit tests for BCH codec operations and Galois field arithmetic."""

from app.security.trustmark_bch.bchecc import BCH

BCH_POLYNOMIAL = 137


def test_bch_init():
    bch = BCH(t=5, poly=BCH_POLYNOMIAL)
    assert bch.ECCstate.m == 7
    assert bch.ECCstate.t == 5
    assert bch.ECCstate.n == 127
    assert bch.get_ecc_bits() == 35
    assert bch.get_ecc_bytes() == 5


def test_bch_encode_decode_clean():
    bch = BCH(t=5, poly=BCH_POLYNOMIAL)
    data = bytearray(b"SecretWM")
    recvecc = bch.encode(data)
    assert len(recvecc) == 5

    # Decoding with no bit flips returns 0
    nflips = bch.decode(data, recvecc)
    assert nflips == 0


def test_bch_encode_decode_with_errors():
    bch = BCH(t=5, poly=BCH_POLYNOMIAL)
    data = bytearray(b"SecretWM")
    original = bytearray(data)
    recvecc = bch.encode(data)
    original_ecc = bytearray(recvecc)

    # Introduce 2 bitflips (within budget of t=5 for short block)
    data[2] ^= 0x01
    recvecc[1] ^= 0x04

    nflips = bch.decode(data, recvecc)
    assert nflips == 2
    assert data == original
    assert recvecc == original_ecc


def test_bch_uncorrectable_errors():
    bch = BCH(t=3, poly=BCH_POLYNOMIAL)
    data = bytearray(b"Short data")
    recvecc = bch.encode(data)

    # Introduce 8 bitflips (well beyond budget of t=3)
    for i in range(min(len(data), 8)):
        data[i] ^= 0xFF

    nflips = bch.decode(data, recvecc)
    assert nflips == -1


def test_galois_field_math():
    bch = BCH(t=4, poly=BCH_POLYNOMIAL)
    # Multiplication by 0
    assert bch.g_mul(0, 5) == 0
    assert bch.g_mul(5, 0) == 0
    # Division by 0 numerator
    assert bch.g_div(0, 5) == 0
    # Square root of 0
    assert bch.g_sqrt(0) == 0

    # Multiplicative inverse: a * a^-1 == 1
    val = 42
    inv = bch.g_inv(val)
    assert bch.g_mul(val, inv) == 1


def test_bch_deg1_and_deg2_roots():
    bch = BCH(t=4, poly=BCH_POLYNOMIAL)
    # deg 1 poly
    p1 = bch.polynomial(deg=1)
    p1.c = [bch.ECCstate.exponents[2], bch.ECCstate.exponents[5]]
    roots1 = bch._solve_deg1_root(p1)
    assert len(roots1) == 1

    # deg 2 poly
    p2 = bch.polynomial(deg=2)
    p2.c = [bch.ECCstate.exponents[1], bch.ECCstate.exponents[3], bch.ECCstate.exponents[7]]
    roots2 = bch._solve_deg2_roots(p2)
    assert isinstance(roots2, list)
