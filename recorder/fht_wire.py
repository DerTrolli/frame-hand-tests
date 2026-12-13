"""Decoder for UmeFrame's hand packets (stdlib only). Port of include/fht/protocol.h (raw v2, 1802 bytes) and
src/output/packet.cpp read_packet() (compact v3, 930 bytes). Tested against bytes made by UmeFrame's own C++ encoder
(tests/gen_fixtures.cpp).

decode(data, quats=True) -> dict(sequence, flags, timestamp_ns, hands=[left, right]) or None for anything else.
Each hand: tracked(bool), side, buttons, flags, gestures, confidence, pinch[4], grip, aim(px,py,pz,qw,qx,qy,qz),
joints = 26 x (x, y, z) in meters, and, with quats=True, jquats = 26 x (w, x, y, z), jradius = 26 floats.
"""
import math
import struct

MAGIC = 0x31544846          # "FHT1"
RAW_VERSION, COMPACT_VERSION = 2, 3
RAW_BYTES, COMPACT_BYTES = 1802, 930
N_JOINTS = 26
FLAG_ROOM_SPACE, FLAG_AHEAD = 1 << 0, 1 << 2     # PacketFlags
POS_STEP, RADIUS_STEP, QSTEP = 0.00002, 0.00001, 1.0 / 32767.0

_HDR = struct.Struct("<IHHIIq")                   # magic, version, size, sequence, flags, timestamp_ns
_RAW_HAND_HEAD = struct.Struct("<BBBB f 4f f 7f")  # tracked side buttons flags confidence pinch[4] grip aim
_RAW_JOINT = struct.Struct("<8f")                  # px py pz qw qx qy qz radius
_C_HAND_HEAD = struct.Struct("<5B B 4B B 3f 3f 4h")  # 5 bytes, conf, pinch[4], grip, palm xyz, aim xyz, aim quat
_C_JOINT0 = struct.Struct("<4hH")                  # palm: quat + radius
_C_JOINT = struct.Struct("<3h4hH")                 # offset from palm, quat, radius
assert _HDR.size == 24 and _RAW_HAND_HEAD.size == 4 + 4 + 16 + 4 + 28
assert 24 + 2 * (_C_HAND_HEAD.size + _C_JOINT0.size + 25 * _C_JOINT.size) == COMPACT_BYTES


def _quat(w, x, y, z, fallback=(1.0, 0.0, 0.0, 0.0)):
    """Compact quaternions: 16-bit components, renormalised (identity when ~0, as read_packet does)."""
    n = math.sqrt(w * w + x * x + y * y + z * z)
    if n > 1e-6:
        return (w / n, x / n, y / n, z / n)
    return fallback


def _decode_raw(data, quats):
    magic, version, size, seq, flags, ts = _HDR.unpack_from(data, 0)
    if magic != MAGIC or version != RAW_VERSION or size != RAW_BYTES:
        return None
    hands, off = [], 24
    for _ in range(2):
        t, side, buttons, hflags, conf, p0, p1, p2, p3, grip, *aim = _RAW_HAND_HEAD.unpack_from(data, off)
        off += _RAW_HAND_HEAD.size
        joints, jq, jr = [], [], []
        for j in range(N_JOINTS):
            v = _RAW_JOINT.unpack_from(data, off + 32 * j)
            joints.append(v[0:3])
            if quats:
                jq.append(v[3:7])
                jr.append(v[7])
        off += 32 * N_JOINTS
        gestures = data[off]
        off += 1
        h = dict(tracked=bool(t), side=side, buttons=buttons, flags=hflags, gestures=gestures, confidence=conf,
                 pinch=[p0, p1, p2, p3], grip=grip, aim=tuple(aim), joints=joints)
        if quats:
            h["jquats"], h["jradius"] = jq, jr
        hands.append(h)
    return dict(sequence=seq, flags=flags, timestamp_ns=ts, hands=hands)


def _decode_compact(data, quats):
    magic, version, size, seq, flags, ts = _HDR.unpack_from(data, 0)
    if magic != MAGIC or version != COMPACT_VERSION or size != COMPACT_BYTES:
        return None
    hands, off = [], 24
    for _ in range(2):
        t, side, buttons, hflags, gestures, c, p0, p1, p2, p3, g, px, py, pz, ax, ay, az, *aq = \
            _C_HAND_HEAD.unpack_from(data, off)
        off += _C_HAND_HEAD.size
        joints, jq, jr = [(px, py, pz)], [], []
        if quats:
            v = _C_JOINT0.unpack_from(data, off)
            jq.append(_quat(*(c_ * QSTEP for c_ in v[:4]), fallback=(1.0, 0.0, 0.0, 0.0)))
            jr.append(v[4] * RADIUS_STEP)
        off += _C_JOINT0.size
        for _j in range(1, N_JOINTS):
            v = _C_JOINT.unpack_from(data, off)
            off += _C_JOINT.size
            joints.append((px + v[0] * POS_STEP, py + v[1] * POS_STEP, pz + v[2] * POS_STEP))
            if quats:
                jq.append(_quat(v[3] * QSTEP, v[4] * QSTEP, v[5] * QSTEP, v[6] * QSTEP))
                jr.append(v[7] * RADIUS_STEP)
        aimq = _quat(*(c_ * QSTEP for c_ in aq))
        h = dict(tracked=bool(t), side=side, buttons=buttons, flags=hflags, gestures=gestures, confidence=c / 255.0,
                 pinch=[p0 / 255.0, p1 / 255.0, p2 / 255.0, p3 / 255.0], grip=g / 255.0,
                 aim=(ax, ay, az) + aimq, joints=joints)
        if quats:
            h["jquats"], h["jradius"] = jq, jr
        hands.append(h)
    return dict(sequence=seq, flags=flags, timestamp_ns=ts, hands=hands)


def decode(data, quats=True):
    """Either form; None if it is neither (wrong size, magic or version)."""
    n = len(data)
    try:
        if n == COMPACT_BYTES:
            return _decode_compact(data, quats)
        if n == RAW_BYTES:
            return _decode_raw(data, quats)
    except struct.error:
        pass
    return None
