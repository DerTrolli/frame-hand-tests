"""Decoder for UmeFrame's hand packets (stdlib only). Port of include/fht/protocol.h (raw v2, 1802 bytes) and
src/output/packet.cpp read_packet() (compact v3, 930 bytes, UmeFrame up to 1.1; compact v5, 1400 bytes, UmeFrame 1.2
and later: the same hand layout, then 10 reserved finger-confidence bytes, the sender's clock and per hand an
optional motion sample). Tested against bytes made by UmeFrame's own C++ encoder (tests/gen_fixtures.cpp).

decode(data, quats=True) -> dict(sequence, flags, timestamp_ns, hands=[left, right]) or None for anything else.
Each hand: tracked(bool), side, buttons, flags, gestures, confidence, pinch[4], grip, aim(px,py,pz,qw,qx,qy,qz),
joints = 26 x (x, y, z) in meters, and, with quats=True, jquats = 26 x (w, x, y, z), jradius = 26 floats.
Also: version (2, 3 or 5); from v5 each hand has held_sample (the tracker skipped this frame to save power and kept the
last measured motion, so it is not a new measurement), upsampled, and the packet has send_ns (sender's clock).
decode(data, upsampler=True) adds hand["upsampler"] (v5, upsampled hands only): root (x,y,z,w,x,y,z), velocity,
angular_velocity (room space), joint_rates (26 x 3, rad/s), time_to_limit_ms (26).
"""
import math
import struct

MAGIC = 0x31544846          # "FHT1"
RAW_VERSION, COMPACT_VERSION, COMPACT_V5 = 2, 3, 5
RAW_BYTES, COMPACT_BYTES, COMPACT_V5_BYTES = 1802, 930, 1400
HAND_HELD_SAMPLE, HAND_UPSAMPLED = 1 << 2, 1 << 3  # per-hand flags, v5 (v3: bit 2 of the PACKET flags was FLAG_AHEAD)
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
_V5_TAIL = struct.Struct("<10x q")               # reserved finger confidences, sender's clock
_V5_MOTION = 12 + 8 + 12 + 12 + N_JOINTS * 6 + N_JOINTS
assert COMPACT_BYTES + _V5_TAIL.size + 2 * _V5_MOTION == COMPACT_V5_BYTES


def _quat(w, x, y, z, fallback=(1.0, 0.0, 0.0, 0.0)):
    """Compact quaternions: 16-bit components, renormalised (identity when ~0, as read_packet does)."""
    n = math.sqrt(w * w + x * x + y * y + z * z)
    if n > 1e-6:
        return (w / n, x / n, y / n, z / n)
    return fallback


def _decode_raw(data, quats, versions=(RAW_VERSION,), any_size=False):
    magic, version, size, seq, flags, ts = _HDR.unpack_from(data, 0)
    if magic != MAGIC or version not in versions or (size != RAW_BYTES and not any_size):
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
    return dict(version=version, sequence=seq, flags=flags, timestamp_ns=ts, hands=hands)


def _decode_compact(data, quats, upsampler=False):
    magic, version, size, seq, flags, ts = _HDR.unpack_from(data, 0)
    want = (COMPACT_V5, COMPACT_V5_BYTES) if len(data) == COMPACT_V5_BYTES else (COMPACT_VERSION, COMPACT_BYTES)
    if magic != MAGIC or (version, size) != want:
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
        if version == COMPACT_V5 and flags & FLAG_ROOM_SPACE == 0:
            hflags &= ~HAND_UPSAMPLED                  # read_packet drops the sample flags outside room space
        h = dict(tracked=bool(t), side=side, buttons=buttons, flags=hflags, gestures=gestures, confidence=c / 255.0,
                 pinch=[p0 / 255.0, p1 / 255.0, p2 / 255.0, p3 / 255.0], grip=g / 255.0,
                 aim=(ax, ay, az) + aimq, joints=joints)
        if version == COMPACT_V5:
            h["held_sample"] = bool(hflags & HAND_HELD_SAMPLE)
            h["upsampled"] = bool(hflags & HAND_UPSAMPLED)
        if quats:
            h["jquats"], h["jradius"] = jq, jr
        hands.append(h)
    out = dict(version=version, sequence=seq, flags=flags, timestamp_ns=ts, hands=hands)
    if version == COMPACT_V5:
        (out["send_ns"],) = _V5_TAIL.unpack_from(data, off)
        off += _V5_TAIL.size
        for h in hands:
            if upsampler and h["upsampled"]:
                h["upsampler"] = _decode_motion(data, off)
            off += _V5_MOTION
    return out


def _decode_motion(data, off):
    root = struct.unpack_from("<3f", data, off)
    off += 12
    q = _quat(*(c * QSTEP for c in struct.unpack_from("<4h", data, off)))
    off += 8
    vel = struct.unpack_from("<3f", data, off)
    ang = struct.unpack_from("<3f", data, off + 12)
    off += 24
    rates = struct.unpack_from("<%dh" % (N_JOINTS * 3), data, off)
    off += N_JOINTS * 6
    return dict(root=root + q, velocity=vel, angular_velocity=ang,
                joint_rates=[tuple(r * 0.001 for r in rates[3 * j:3 * j + 3]) for j in range(N_JOINTS)],
                time_to_limit_ms=list(data[off:off + N_JOINTS]))


def decode(data, quats=True, upsampler=False):
    """Either form; None if it is neither (wrong size, magic or version)."""
    n = len(data)
    try:
        if n in (COMPACT_BYTES, COMPACT_V5_BYTES):
            return _decode_compact(data, quats, upsampler)
        if n == RAW_BYTES:
            return _decode_raw(data, quats)
    except struct.error:
        pass
    return None


def decode_struct(data, quats=True):
    """The in-memory wire::Packet (1802 bytes, any version): what UmeFrame's read_packet() makes of a compact packet.
    For tests against the C++ side; trackers send the compact form."""
    try:
        return _decode_raw(data, quats, versions=(RAW_VERSION, COMPACT_VERSION, COMPACT_V5), any_size=True) if len(data) == RAW_BYTES else None
    except struct.error:
        return None
