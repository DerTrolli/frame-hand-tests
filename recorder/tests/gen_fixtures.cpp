// Writes known hand packets, encoded by UmeFrame's own code (output/packet.cpp), for the Python decoder test.
//   g++ -std=c++17 -I$UME/src -I$UME/include gen_fixtures.cpp $UME/src/output/packet.cpp -o gen_fixtures
//   ./gen_fixtures fixtures.bin
// File: repeated [u32 n][n bytes] triples per packet: the Packet struct as it is in memory (1802 B), the packet as it
// goes on the network (compact: v3, 930 B with UmeFrame up to 1.1; v5, 1400 B with 1.2), and read_packet(compact)
// re-serialised as that struct (what UmeFrame's own decoder makes of the compact bytes).
// With UmeFrame 1.2 (kCompactVersion 5) a fourth packet carries upsampler motion samples (held + upsampled hands).
#include <cmath>
#include <cstdio>
#include <cstring>
#include <vector>

#include "output/packet.h"

using namespace fht;

namespace {
struct V { float x, y, z; };

// Same geometry as bench/tests/test_bench.py make_hand: hand points -z, fingers curl toward +y.
HandFrame make_hand(const float curl[4], bool thumb_out, V origin, float conf) {
    V J[26];
    for (auto& j : J) j = {0, 0, 0};
    J[0] = {0, 0, -0.04f};
    const float xs[4] = {-0.03f, -0.01f, 0.01f, 0.03f};
    const float lens[4] = {0.045f, 0.04f, 0.025f, 0.02f};
    for (int f = 0; f < 4; ++f) {
        int base = 6 + 5 * f;
        V pos = {xs[f], 0, -0.02f};
        J[base] = pos;
        float ang = 0;
        for (int b = 0; b < 4; ++b) {
            if (b > 0) ang += curl[f] * float(M_PI) / 180.0f;
            pos = {pos.x, pos.y + std::sin(ang) * lens[b], pos.z - std::cos(ang) * lens[b]};
            J[base + 1 + b] = pos;
        }
    }
    if (thumb_out) {
        J[2] = {-0.02f, 0, -0.01f}; J[3] = {-0.04f, 0, -0.03f}; J[4] = {-0.06f, 0, -0.05f}; J[5] = {-0.08f, 0, -0.07f};
    } else {
        J[2] = {-0.02f, 0, -0.01f}; J[3] = {-0.025f, 0.01f, -0.035f}; J[4] = {-0.02f, 0.015f, -0.05f};
        J[5] = {-0.01f, 0.015f, -0.06f};
    }
    HandFrame h;
    h.hand.tracked = true;
    h.hand.confidence = conf;
    for (int j = 0; j < kJointCount; ++j) {
        float a = 0.05f * float(j + 1);  // a different small rotation per joint
        h.hand.joints[j].pose.position = {J[j].x + origin.x, J[j].y + origin.y, J[j].z + origin.z};
        h.hand.joints[j].pose.orientation = {std::cos(a / 2), std::sin(a / 2) * 0.6f, std::sin(a / 2) * 0.8f, 0};
        h.hand.joints[j].radius = 0.004f + 0.0003f * j;
    }
    h.aim = {{origin.x, origin.y, origin.z}, {0.9f, 0.1f, 0.3f, 0.3f}};
    return h;
}

void put(FILE* f, const void* p, uint32_t n) {
    std::fwrite(&n, 4, 1, f);
    std::fwrite(p, 1, n, f);
}
}  // namespace

int main(int argc, char** argv) {
    if (argc < 2) return 2;
    FILE* f = std::fopen(argv[1], "wb");
    if (!f) return 1;
    const float open[4] = {0, 0, 0, 0}, fist[4] = {75, 75, 75, 75}, mid_only[4] = {75, 0, 75, 75};
    HandFrame none;  // untracked
    std::vector<std::pair<HandFrame, HandFrame>> sets;
    {
        HandFrame l = make_hand(open, true, {-0.15f, -0.20f, -0.40f}, 0.93f);
        HandFrame r = make_hand(fist, false, {0.12f, -0.22f, -0.38f}, 0.71f);
        l.pinch[0] = 0.25f; l.pinch[3] = 1.0f; l.grip = 0.1f; l.buttons = wire::kIndexPinch | wire::kDashboardArmed;
        r.pinch[1] = 0.5f; r.grip = 1.0f; r.buttons = wire::kGrip; r.gestures = wire::kThumbTap | wire::kIndexPoint;
        sets.push_back({l, r});
    }
    sets.push_back({none, make_hand(mid_only, false, {0.10f, -0.20f, -0.40f}, 0.85f)});
    sets.push_back({make_hand(open, true, {-0.10f, -0.20f, -0.40f}, 0.99f), make_hand(open, true, {0.10f, -0.20f, -0.40f}, 0.5f)});
    uint32_t seq = 1000;
    for (auto& s : sets) {
        wire::Packet p = make_packet(s.first, s.second, seq++, 123456789012345LL + seq);
        p.flags = wire::kRoomSpace;
        uint8_t buf[kWireBytes];
        int n = encode_packet(p, buf);
        if (n != kWireBytes) return 3;
        wire::Packet back;
        if (!read_packet(buf, n, back)) return 4;
        put(f, &p, sizeof(p));
        put(f, buf, n);
        put(f, &back, sizeof(back));
    }
#ifdef FHT_PACKET_V5
    {   // 1.2: both hands upsampled (the right one a held sample), with made-up motion samples
        wire::Packet p = make_packet(sets[2].first, sets[2].second, seq++, 123456789012345LL + seq);
        p.flags = wire::kRoomSpace | wire::kPcStreaming;
        p.hands[0].flags = wire::kUpsampled | wire::kControllerHeld | (2u << wire::kUpsamplerPresetShift);
        p.hands[1].flags = wire::kUpsampled | wire::kHeldSample | wire::kUpsamplerRestart;
        wire::UpsamplerPacket u;
        u.send_ns = 987654321098LL;
        for (int s = 0; s < 2; ++s) {
            wire::UpsamplerHand& h = u.hands[s];
            h.root = {0.1f * (s + 1), -0.2f, -0.4f, 0.9f, 0.1f, 0.3f, 0.3f};
            h.velocity = {0.5f * (s + 1), -0.25f, 1.5f};
            h.angular_velocity = {0.1f, 0.2f, -0.3f * (s + 1)};
            for (int j = 0; j < wire::kHandJoints; ++j) {
                h.joint_rates[j] = {0.001f * j, -0.002f * j, 0.5f - 0.01f * j};
                h.time_to_limit_ms[j] = static_cast<uint8_t>(j * 9);
            }
        }
        uint8_t buf[kWireBytes];
        int n = encode_packet(p, buf, u);
        if (n != kWireBytes) return 5;
        wire::Packet back;
        if (!read_packet(buf, n, back)) return 6;
        put(f, &p, sizeof(p));
        put(f, buf, n);
        put(f, &back, sizeof(back));
    }
#endif
    std::fclose(f);
    return 0;
}
