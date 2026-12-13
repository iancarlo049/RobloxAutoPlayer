"""Writes songs/Ode to Joy (demo).mid - a public-domain melody with chords,
handy for checking that the player works in-game."""
import os
import struct

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(os.path.dirname(HERE), "songs", "Ode to Joy (demo).mid")

E, F, G, D, C = 64, 65, 67, 62, 60
melody = [E, E, F, G, G, F, E, D, C, C, D, E, E, D, D,
          E, E, F, G, G, F, E, D, C, C, D, E, D, C, C]
lengths = [1] * 12 + [1.5, 0.5, 2] + [1] * 12 + [1.5, 0.5, 2]
bass = {0: [48, 55], 4: [43, 50], 8: [48, 55], 12: [43, 50],
        16: [48, 55], 20: [43, 50], 24: [48, 55], 28: [43, 48, 55]}


def varlen(n):
    out = [n & 0x7F]
    n >>= 7
    while n:
        out.append((n & 0x7F) | 0x80)
        n >>= 7
    return bytes(reversed(out))


def main():
    tpq = 480
    events = []  # (tick, order, bytes)
    t = 0.0
    for i, (p, ln) in enumerate(zip(melody, lengths)):
        tick = int(t * tpq)
        end = int((t + ln) * tpq) - 10
        events += [(tick, 1, bytes([0x90, p, 90])), (end, 0, bytes([0x80, p, 0]))]
        if i in bass:
            for b in bass[i]:
                events += [(tick, 1, bytes([0x90, b, 70])), (tick + 4 * tpq - 10, 0, bytes([0x80, b, 0]))]
        t += ln
    events.sort()
    body = b"\x00\xff\x51\x03" + (600000).to_bytes(3, "big")  # 100 bpm
    last = 0
    for tick, _, ev in events:
        body += varlen(tick - last) + ev
        last = tick
    body += b"\x00\xff\x2f\x00"
    data = b"MThd" + struct.pack(">IHHH", 6, 0, 1, tpq) + b"MTrk" + struct.pack(">I", len(body)) + body
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    with open(OUT, "wb") as f:
        f.write(data)
    print("wrote", OUT)


if __name__ == "__main__":
    main()
