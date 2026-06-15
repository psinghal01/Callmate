"""Pure-Python G.711 mu-law <-> PCM16 audio helpers (no audioop or ffmpeg needed)."""

import struct

# Precomputed G.711 mu-law -> signed 16-bit PCM lookup table
def _build_mulaw_table() -> tuple[int, ...]:
    table: list[int] = []
    for byte in range(256):
        val = ~byte & 0xFF
        sign = val & 0x80
        exponent = (val >> 4) & 0x07
        mantissa = val & 0x0F
        sample = ((mantissa << 3) + 0x84) << exponent
        sample -= 0x84
        table.append(-sample if sign else sample)
    return tuple(table)


_MULAW_TO_PCM = _build_mulaw_table()


def mulaw_8k_to_pcm16_16k(mulaw_bytes: bytes) -> bytes:
    """Decode 8kHz G.711 mu-law bytes and 2x upsample to 16kHz PCM16 (little-endian)."""
    if not mulaw_bytes:
        return b""

    samples_8k = [_MULAW_TO_PCM[b] for b in mulaw_bytes]
    n = len(samples_8k)
    out = bytearray(n * 4)  # 2x samples, 2 bytes each

    for i, s0 in enumerate(samples_8k):
        s1 = samples_8k[i + 1] if i + 1 < n else s0
        mid = (s0 + s1) >> 1
        struct.pack_into("<hh", out, i * 4, s0, mid)

    return bytes(out)
