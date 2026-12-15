// Pure helpers of handrec-panel (no OpenVR), tested by test_panel_core.cpp on any machine.
#pragma once
#include <cmath>
#include <cstdio>
#include <string>

namespace handrec {

// A card placed `dist` metres ahead of the head, turned to face it, level (yaw only), `up` metres above eye height.
// `head` is a row-major 3x4 head-to-world matrix (OpenVR HmdMatrix34_t layout). Writes a 3x4 matrix to `out`.
inline void place_card(const float head[3][4], float dist, float up, float out[3][4]) {
    float fx = -head[0][2], fz = -head[2][2];          // the head looks along its -Z
    float n = std::sqrt(fx * fx + fz * fz);
    if (n < 1e-4f) { fx = 0.f; fz = -1.f; n = 1.f; }   // looking straight up or down: fall back to world -Z
    fx /= n;
    fz /= n;
    // The overlay is seen from its +Z side, so its +Z must point back at the head: (sin a, 0, cos a) = (-fx, 0, -fz).
    const float s = -fx, c = -fz;
    const float rot[3][3] = {{c, 0.f, s}, {0.f, 1.f, 0.f}, {-s, 0.f, c}};
    for (int r = 0; r < 3; ++r)
        for (int k = 0; k < 3; ++k) out[r][k] = rot[r][k];
    out[0][3] = head[0][3] + fx * dist;
    out[1][3] = head[1][3] + up;
    out[2][3] = head[2][3] + fz * dist;
}

// OpenVR counts mouse y from the bottom of the overlay; the app's layouts count from the top.
inline int top_y(float mouse_y, int height) { return int(std::lround(float(height) - mouse_y)); }

// One command line from the app: "<verb> [argument]".
struct Command {
    std::string verb, arg;
};
inline Command parse(const std::string& line) {
    Command c;
    size_t b = line.find_first_not_of(" \t\r\n");
    if (b == std::string::npos) return c;
    size_t e = line.find_last_not_of(" \t\r\n");
    std::string t = line.substr(b, e - b + 1);
    size_t sp = t.find(' ');
    c.verb = t.substr(0, sp);
    if (sp != std::string::npos) c.arg = t.substr(t.find_first_not_of(' ', sp));
    return c;
}

}  // namespace handrec
