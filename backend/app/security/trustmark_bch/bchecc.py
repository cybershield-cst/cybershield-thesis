# ruff: noqa
# Copyright 2023 Adobe
# All Rights Reserved.

# NOTICE: Adobe permits you to use, modify, and distribute this file in
# accordance with the terms of the Adobe license agreement accompanying
# it.

from __future__ import annotations

import functools
import threading
from copy import deepcopy
from dataclasses import dataclass


@dataclass
class CyclicContext:
    g: list[int]
    l: int
    ecclen: int
    plen: int


class BCH:
    @dataclass
    class params:
        m: int
        t: int
        poly: int

    @dataclass
    class polynomial:
        deg: int

    ### GALOIS OPERATIONS

    def g_inv(self, a):
        return self.ECCstate.exponents[self.ECCstate.n - self.ECCstate.logarithms[a]]

    def g_sqrt(self, a):
        if a:
            return self.ECCstate.exponents[self.mod(2 * self.ECCstate.logarithms[a])]
        return 0

    def mod(self, v):
        if v < self.ECCstate.n:
            return v
        return v - self.ECCstate.n

    def g_mul(self, a, b):
        if a > 0 and b > 0:
            res = self.mod(self.ECCstate.logarithms[a] + self.ECCstate.logarithms[b])
            return self.ECCstate.exponents[res]
        return 0

    def g_div(self, a, b):
        if a:
            return self.ECCstate.exponents[
                self.mod(self.ECCstate.logarithms[a] + self.ECCstate.n - self.ECCstate.logarithms[b])
            ]
        return 0

    def modn(self, v):
        n = self.ECCstate.n
        while v >= n:
            v -= n
            v = (v & n) + (v >> self.ECCstate.m)
        return v

    def g_log(self, x):
        return self.ECCstate.logarithms[x]

    def a_ilog(self, x):
        return self.mod(self.ECCstate.n - self.ECCstate.logarithms[x])

    def g_pow(self, i):
        return self.ECCstate.exponents[self.modn(i)]

    def deg(self, x):
        return (x.bit_length() - 1) if x > 0 else 0

    def ceilop(self, a, b):
        return int((a + b - 1) / b)

    def load4bytes(self, data):
        w = 0
        w += data[0] << 24
        w += data[1] << 16
        w += data[2] << 8
        w += data[3] << 0
        return w

    def get_ecc_bits(self):
        return self.ECCstate.ecc_bits

    def get_ecc_bytes(self):
        return self.ceilop(self.ECCstate.m * self.ECCstate.t, 8)

    # ROOT FINDING HELPERS

    def _solve_deg1_root(self, poly) -> list[int]:
        if poly.c[0]:
            return [
                self.mod(self.ECCstate.n - self.ECCstate.logarithms[poly.c[0]] + self.ECCstate.logarithms[poly.c[1]])
            ]
        return []

    def _solve_deg2_roots(self, poly) -> list[int]:
        roots = []
        if not (poly.c[0] and poly.c[1]):
            return roots
        l0 = self.ECCstate.logarithms[poly.c[0]]
        l1 = self.ECCstate.logarithms[poly.c[1]]
        l2 = self.ECCstate.logarithms[poly.c[2]]

        u = self.g_pow(l0 + l2 + 2 * (self.ECCstate.n - l1))
        r = 0
        v = u
        while v:
            i = self.deg(v)
            r ^= self.ECCstate.elp_pre[i]
            v ^= 1 << i
        if self.g_sqrt(r) ^ r == u:
            roots.append(self.modn(2 * self.ECCstate.n - l1 - self.ECCstate.logarithms[r] + l2))
            roots.append(self.modn(2 * self.ECCstate.n - l1 - self.ECCstate.logarithms[r ^ 1] + l2))
        return roots

    def _eval_chien_step(self, deg: int, rep: list[int], syn0: int, i: int) -> int:
        syn = syn0
        for j in range(1, deg + 1):
            m = rep[j]
            if m >= 0:
                syn ^= self.g_pow(m + j * i)
        return syn

    def _build_chien_rep(self, poly) -> tuple[list[int], int]:
        d = poly.deg
        rep = [0] * (self.ECCstate.t * 2)
        l = self.ECCstate.n - self.g_log(poly.c[d])
        for i in range(d):
            rep[i] = self.mod(self.g_log(poly.c[i]) + l) if poly.c[i] else -1
        rep[d] = 0
        syn0 = self.g_div(poly.c[0], poly.c[d])
        return rep, syn0

    def _search_chien_range(self, start_i: int, d: int, rep: list[int], syn0: int) -> list[int]:
        roots = []
        for i in range(start_i, self.ECCstate.n + 1):
            if self._eval_chien_step(d, rep, syn0, i) == 0:
                roots.append(self.ECCstate.n - i)
                if len(roots) == d:
                    return roots
        return roots

    def _solve_chien_roots(self, k: int, poly) -> list[int] | None:
        k_bits = k * 8 + self.ECCstate.ecc_bits
        rep, syn0 = self._build_chien_rep(poly)
        roots = self._search_chien_range(self.ECCstate.n - k_bits + 1, poly.deg, rep, syn0)
        return roots if len(roots) == poly.deg else None

    def getroots(self, k, poly):
        if poly.deg == 1:
            roots = self._solve_deg1_root(poly)
        elif poly.deg == 2:
            roots = self._solve_deg2_roots(poly)
        elif poly.deg > 2:
            roots = self._solve_chien_roots(k, poly)
            if roots is None:
                self.ECCstate.errloc = []
                return -1
        else:
            roots = []

        self.ECCstate.errloc = roots
        return len(roots)

    # ENCODING HELPERS

    def _encode_word_chunk(self, w: int, r: list[int], l: int) -> None:
        w ^= r[0]
        step = l + 1
        p0 = step * (w & 0xFF)
        p1 = 256 * step + step * ((w >> 8) & 0xFF)
        p2 = 512 * step + step * ((w >> 16) & 0xFF)
        p3 = 768 * step + step * ((w >> 24) & 0xFF)
        tab = self.ECCstate.cyclic_tab
        for i in range(l):
            r[i] = r[i + 1] ^ tab[p0 + i] ^ tab[p1 + i] ^ tab[p2 + i] ^ tab[p3 + i]
        r[l] = tab[p0 + l] ^ tab[p1 + l] ^ tab[p2 + l] ^ tab[p3 + l]

    def _encode_trailing_byte(self, byte_val: int, ecc: list[int], l: int) -> None:
        tab = self.ECCstate.cyclic_tab
        pidx = (l + 1) * (((ecc[0] >> 24) ^ byte_val) & 0xFF)
        for i in range(l):
            ecc[i] = (((ecc[i] << 8) & 0xFFFFFFFF) | (ecc[i + 1] >> 24)) ^ tab[pidx]
            pidx += 1
        ecc[l] = ((ecc[l] << 8) & 0xFFFFFFFF) ^ tab[pidx]

    def _serialize_ecc_words(self, r: list[int]) -> bytearray:
        eccout = []
        for e in r:
            eccout.append((e >> 24) & 0xFF)
            eccout.append((e >> 16) & 0xFF)
            eccout.append((e >> 8) & 0xFF)
            eccout.append(e & 0xFF)
        return bytearray(eccout[: self.ECCstate.ecc_bytes])

    def encode(self, data):
        with self._lock:
            datalen = len(data)
            l = self.ceilop(self.ECCstate.m * self.ECCstate.t, 32) - 1
            ecc_max_words = self.ceilop(31 * 64, 32)
            r = [0] * ecc_max_words

            offset = 0
            mlen = datalen // 4
            while mlen > 0:
                w = self.load4bytes(data[offset : offset + 4])
                self._encode_word_chunk(w, r, l)
                offset += 4
                mlen -= 1

            for byte_val in data[offset:]:
                self._encode_trailing_byte(byte_val, r, l)

            self.ECCstate.ecc_buf = r
            return self._serialize_ecc_words(r)

    # DECODING HELPERS

    def _load_ecc_words(self, recvecc: bytearray | bytes) -> list[int]:
        ecclen = len(recvecc)
        mlen = ecclen // 4
        eccbuf = []
        offset = 0
        for _ in range(mlen):
            w = self.load4bytes(recvecc[offset : offset + 4])
            eccbuf.append(w)
            offset += 4
        leftdata = ecclen - offset
        if leftdata > 0:
            padded = recvecc[offset:] + bytes([0] * (4 - leftdata))
            eccbuf.append(self.load4bytes(padded))
        return eccbuf

    def _xor_and_check_ecc_buffer(self, eccbuf: list[int]) -> bool:
        eccwords = self.ceilop(self.ECCstate.m * self.ECCstate.t, 32)
        total_sum = 0
        for i in range(eccwords):
            self.ECCstate.ecc_buf[i] ^= eccbuf[i]
            total_sum |= self.ECCstate.ecc_buf[i]
        return total_sum != 0

    def _accumulate_poly_syndromes(self, poly: int, s: int, syn: list[int], t: int) -> None:
        while poly:
            i = (poly.bit_length() - 1) if poly > 0 else 0
            for j in range(0, 2 * t, 2):
                syn[j] ^= self.g_pow((j + 1) * (i + s))
            poly ^= 1 << i

    def _compute_syndromes(self, eccbuf: list[int]) -> list[int] | None:
        if not self._xor_and_check_ecc_buffer(eccbuf):
            return None

        s = self.ECCstate.ecc_bits
        t = self.ECCstate.t
        syn = [0] * (2 * t)
        m = s & 31
        synbuf = self.ECCstate.ecc_buf
        if m:
            synbuf[s // 32] &= ~((1 << (32 - m)) - 1)

        synptr = 0
        while s > 0 or synptr == 0:
            poly = synbuf[synptr]
            synptr += 1
            s -= 32
            self._accumulate_poly_syndromes(poly, s, syn, t)

        for i in range(t):
            syn[2 * i + 1] = self.g_sqrt(syn[i])

        return syn

    def _berlekamp_massey_step(self, i: int, d: int, state: dict) -> None:
        n = self.ECCstate.n
        k = 2 * i - state["pp"]
        elp_copy = deepcopy(state["elp"])
        tmp = self.g_log(d) + n - self.g_log(state["pd"])
        for j in range(state["pelp"].deg + 1):
            if state["pelp"].c[j]:
                l = self.g_log(state["pelp"].c[j])
                state["elp"].c[j + k] ^= self.g_pow(tmp + l)

        tmp_deg = state["pelp"].deg + k
        if tmp_deg > state["elp"].deg:
            state["elp"].deg = tmp_deg
            state["pelp"] = elp_copy
            state["pd"] = d
            state["pp"] = 2 * i

    def _update_discrepancy(self, syn: list[int], elp_c: list[int], elp_deg: int, i: int) -> int:
        d = syn[2 * i + 2]
        for j in range(1, elp_deg + 1):
            d ^= self.g_mul(elp_c[j], syn[2 * i + 2 - j])
        return d

    def _berlekamp_massey(self, syn: list[int]):
        t = self.ECCstate.t
        state = {
            "pp": -1,
            "pd": 1,
            "pelp": self.polynomial(deg=0),
            "elp": self.polynomial(deg=0),
        }
        state["pelp"].c = [0] * (2 * t)
        state["pelp"].c[0] = 1
        state["elp"].c = [0] * (2 * t)
        state["elp"].c[0] = 1

        d = syn[0]
        for i in range(t):
            if state["elp"].deg > t:
                break
            if d:
                self._berlekamp_massey_step(i, d, state)
            if i < t - 1:
                d = self._update_discrepancy(syn, state["elp"].c, state["elp"].deg, i)

        return state["elp"] if state["elp"].deg <= t else None

    def _remap_error_locations(self, nroots: int, nbits: int) -> bool:
        for i in range(nroots):
            if self.ECCstate.errloc[i] >= nbits:
                return False
            loc = nbits - 1 - self.ECCstate.errloc[i]
            self.ECCstate.errloc[i] = (loc & ~7) | (7 - (loc & 7))
        return True

    def _flip_single_bit(self, bitflip: int, data: bytearray, recvecc: bytearray) -> None:
        byte_idx = bitflip // 8
        bit_mask = 1 << (bitflip & 7)
        if byte_idx < len(data):
            data[byte_idx] ^= bit_mask
        else:
            recvecc[byte_idx - len(data)] ^= bit_mask

    def _apply_bitflips(self, data: bytearray, recvecc: bytearray, nroots: int) -> int:
        nbits = (len(data) * 8) + self.ECCstate.ecc_bits
        if not self._remap_error_locations(nroots, nbits):
            return -1

        max_bits = (len(data) + len(recvecc)) * 8
        for bitflip in self.ECCstate.errloc:
            if bitflip < max_bits:
                self._flip_single_bit(bitflip, data, recvecc)
        return nroots

    def decode(self, data, recvecc):
        with self._lock:
            self.encode(data)
            self.ECCstate.errloc = []

            eccbuf = self._load_ecc_words(recvecc)
            syn = self._compute_syndromes(eccbuf)
            if syn is None:
                return 0

            elp = self._berlekamp_massey(syn)
            if elp is None:
                return -1

            self.ECCstate.elp = elp
            nroots = self.getroots(len(data), elp)
            if nroots < 0 or nroots != elp.deg:
                return -1

            return self._apply_bitflips(data, recvecc, nroots)

    # CYCLIC TABLE GENERATION

    def _accumulate_cyclic_word(self, g: list[int], d: int, j: int, plen: int) -> int:
        hi = ((g[j] << (d + 1)) & 0xFFFFFFFF) if d < 31 else 0
        lo = (g[j + 1] >> (31 - d)) if (j + 1 < plen) else 0
        return hi | lo

    def _process_cyclic_step(self, ctx: CyclicContext, data: int, offset: int) -> int:
        d = (data.bit_length() - 1) if data > 0 else 0
        next_data = data ^ (ctx.g[0] >> (31 - d))
        g = ctx.g
        plen = ctx.plen
        tab = self.ECCstate.cyclic_tab
        for j in range(ctx.ecclen):
            hi = ((g[j] << (d + 1)) & 0xFFFFFFFF) if d < 31 else 0
            lo = (g[j + 1] >> (31 - d)) if (j + 1 < plen) else 0
            tab[j + offset] ^= (hi | lo)
        return next_data

    def _build_cyclic_entry(self, ctx: CyclicContext, i: int, b: int) -> None:
        offset = (b * 256 + i) * ctx.l
        data = i << (8 * b)
        while data:
            data = self._process_cyclic_step(ctx, data, offset)

    def build_cyclic(self, g: list[int]) -> None:
        l = self.ceilop(self.ECCstate.m * self.ECCstate.t, 32)
        plen = self.ceilop(self.ECCstate.ecc_bits + 1, 32)
        ecclen = self.ceilop(self.ECCstate.ecc_bits, 32)
        self.ECCstate.cyclic_tab = [0] * (4 * 256 * l)
        ctx = CyclicContext(g=g, l=l, ecclen=ecclen, plen=plen)

        for i in range(256):
            for b in range(4):
                self._build_cyclic_entry(ctx, i, b)

    # INITIALIZATION HELPERS

    def _init_galois_field(self, m: int, poly: int) -> None:
        x = 1
        k = 1 << m
        for i in range(self.ECCstate.n):
            self.ECCstate.exponents[i] = x
            self.ECCstate.logarithms[x] = i
            x *= 2
            if x & k:
                x ^= poly
        self.ECCstate.logarithms[0] = 0
        self.ECCstate.exponents[self.ECCstate.n] = 1

    def _find_generator_roots(self, m: int, t: int) -> list[int]:
        roots = [0] * (self.ECCstate.n + 1)
        for i in range(t):
            r = 2 * i + 1
            for _ in range(m):
                roots[r] = 1
                r = self.mod(2 * r)
        return roots

    def _build_generator_polynomial(self, roots: list[int], m: int, t: int):
        g = self.polynomial(deg=0)
        g.c = [0] * ((m * t) + 1)
        g.c[0] = 1
        for i in range(self.ECCstate.n):
            if roots[i]:
                r = self.ECCstate.exponents[i]
                g.c[g.deg + 1] = 1
                for j in range(g.deg, 0, -1):
                    g.c[j] = self.g_mul(g.c[j], r) ^ g.c[j - 1]
                g.c[0] = self.g_mul(g.c[0], r)
                g.deg += 1
        return g

    def _pack_generator_poly(self, g) -> list[int]:
        genpoly = [0] * self.ceilop(self.ECCstate.m * self.ECCstate.t + 1, 32)
        n = g.deg + 1
        idx = 0
        while n > 0:
            nbits = min(n, 32)
            word = 0
            for j in range(nbits):
                if g.c[n - 1 - j]:
                    word |= 1 << (31 - j)
            genpoly[idx] = word
            idx += 1
            n -= nbits
        return genpoly

    def _compute_affine_exp(self, m: int) -> int:
        for i in range(m):
            total_sum = 0
            for j in range(m):
                total_sum ^= self.g_pow(i * (1 << j))
            if total_sum:
                return self.ECCstate.exponents[i]
        return 0

    def _record_elp_candidate(self, y: int, m: int, precomp: list[int], x: int) -> bool:
        if y:
            r = self.g_log(y)
            if r < m and not precomp[r]:
                self.ECCstate.elp_pre[r] = x
                precomp[r] = 1
                return True
        return False

    def _precompute_elp(self, m: int, aexp: int) -> None:
        precomp = [0] * 31
        remaining = m
        x = 0
        while x <= self.ECCstate.n and remaining > 0:
            y = self.g_sqrt(x) ^ x
            if self._record_elp_candidate(y, m, precomp, x) or self._record_elp_candidate(y ^ aexp, m, precomp, x):
                remaining -= 1
            x += 1

    def __init__(self, t, poly):
        self._lock = threading.RLock()
        tmp = poly
        m = 0
        while tmp >> 1:
            tmp = tmp >> 1
            m += 1

        self.ECCstate = self.params(m=m, t=t, poly=poly)
        self.ECCstate.n = (1 << m) - 1
        words = self.ceilop(m * t, 32)
        self.ECCstate.ecc_bytes = self.ceilop(m * t, 8)
        self.ECCstate.cyclic_tab = [0] * (words * 1024)
        self.ECCstate.syn = [0] * (2 * t)
        self.ECCstate.elp = [0] * (t + 1)
        self.ECCstate.errloc = [0] * t

        self.ECCstate.exponents = [0] * (1 + self.ECCstate.n)
        self.ECCstate.logarithms = [0] * (1 + self.ECCstate.n)
        self.ECCstate.elp_pre = [0] * (1 + self.ECCstate.m)

        self._init_galois_field(m, poly)

        roots = self._find_generator_roots(m, t)
        g = self._build_generator_polynomial(roots, m, t)
        self.ECCstate.ecc_bits = g.deg

        genpoly = self._pack_generator_poly(g)
        self.build_cyclic(genpoly)

        aexp = self._compute_affine_exp(m)
        self._precompute_elp(m, aexp)

    def clone(self) -> BCH:
        """Create a new BCH instance with separate working state sharing immutable tables."""
        inst = BCH.__new__(BCH)
        inst._lock = threading.RLock()
        inst.ECCstate = self.params(m=self.ECCstate.m, t=self.ECCstate.t, poly=self.ECCstate.poly)
        inst.ECCstate.n = self.ECCstate.n
        inst.ECCstate.ecc_bytes = self.ECCstate.ecc_bytes
        inst.ECCstate.ecc_bits = self.ECCstate.ecc_bits
        inst.ECCstate.cyclic_tab = self.ECCstate.cyclic_tab
        inst.ECCstate.exponents = self.ECCstate.exponents
        inst.ECCstate.logarithms = self.ECCstate.logarithms
        inst.ECCstate.elp_pre = self.ECCstate.elp_pre
        inst.ECCstate.syn = [0] * (2 * self.ECCstate.t)
        inst.ECCstate.elp = [0] * (self.ECCstate.t + 1)
        inst.ECCstate.errloc = [0] * self.ECCstate.t
        inst.ECCstate.ecc_buf = None
        return inst


@functools.lru_cache(maxsize=16)
def _get_precomputed_bch(t: int, poly: int) -> BCH:
    return BCH(t, poly)


def get_bch(t: int, poly: int) -> BCH:
    """Factory for BCH instances: reuses cached precomputed tables with independent working state."""
    proto = _get_precomputed_bch(t, poly)
    return proto.clone()
