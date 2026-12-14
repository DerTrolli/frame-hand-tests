// gazedot: shows one calibration dot fixed to the headset view and reports trigger (pinch) presses.
//
// A tiny OpenVR overlay helper driven over stdin/stdout by gazecal.py, which reads the gaze and does
// the fitting. Commands (one per line on stdin):
//   show <yaw_deg> <pitch_deg>   dot at that head-relative direction (yaw +left, pitch +up), 1.5 m away
//   pulse                        briefly shrink the dot (feedback that a sample was taken)
//   hide
//   quit
// Events (one per line on stdout):
//   ready <controller_state_ok 0|1>
//   press <device_index> <role>  trigger pressed on any controller (UmeFrame's index pinch is its trigger)
//   release <device_index>
//   bye
//
// It never writes to any SteamVR setting. It quits when stdin closes or SteamVR quits.
#include <openvr.h>

#include <poll.h>
#include <unistd.h>

#include <algorithm>
#include <chrono>
#include <cmath>
#include <cstdio>
#include <cstring>
#include <string>
#include <thread>
#include <vector>

namespace {

constexpr float kDistance = 1.5f;     // m
constexpr float kDotDeg = 1.2f;       // dot diameter as seen, degrees
constexpr int kTex = 64;              // texture size, pixels

std::vector<uint8_t> MakeDot(float ring_only_frac) {
    std::vector<uint8_t> px(kTex * kTex * 4, 0);
    const float c = (kTex - 1) / 2.0f, r = kTex / 2.0f - 1;
    for (int y = 0; y < kTex; ++y)
        for (int x = 0; x < kTex; ++x) {
            const float d = std::hypot(x - c, y - c);
            uint8_t *p = &px[(y * kTex + x) * 4];
            float a = std::clamp(r - d, 0.0f, 1.0f);  // anti-aliased edge
            if (d < r * 0.18f) {                       // black centre to fixate on
                p[0] = p[1] = p[2] = 0;
            } else if (d < r * ring_only_frac) {
                p[0] = 255, p[1] = 255, p[2] = 255;
            } else {
                p[0] = 255, p[1] = 170, p[2] = 30;     // orange rim
            }
            p[3] = uint8_t(a * 255);
        }
    return px;
}

vr::HmdMatrix34_t DotPose(float yaw_deg, float pitch_deg) {
    // Head space: -Z forward, +X right, +Y up. Yaw +left turns toward -X.
    const float y = yaw_deg * float(M_PI) / 180, p = pitch_deg * float(M_PI) / 180;
    // Rotation: yaw about Y, then pitch about X; the overlay's +Z faces back toward the eye.
    const float cy = std::cos(y), sy = std::sin(y), cp = std::cos(p), sp = std::sin(p);
    // R = Ry(y) * Rx(p)
    const float r[3][3] = {{cy, sy * sp, sy * cp}, {0, cp, -sp}, {-sy, cy * sp, cy * cp}};
    vr::HmdMatrix34_t m{};
    for (int i = 0; i < 3; ++i)
        for (int j = 0; j < 3; ++j) m.m[i][j] = r[i][j];
    // Position: distance along the rotated -Z axis.
    m.m[0][3] = -r[0][2] * kDistance;
    m.m[1][3] = -r[1][2] * kDistance;
    m.m[2][3] = -r[2][2] * kDistance;
    return m;
}

#define Out(...) (std::printf(__VA_ARGS__), std::putchar('\n'), std::fflush(stdout))

}  // namespace

int main() {
    vr::EVRInitError err = vr::VRInitError_None;
    vr::IVRSystem *sys = vr::VR_Init(&err, vr::VRApplication_Overlay);
    if (!sys) {
        std::fprintf(stderr, "gazedot: VR_Init failed: %s\n", vr::VR_GetVRInitErrorAsEnglishDescription(err));
        return 2;
    }
    vr::IVROverlay *ov = vr::VROverlay();
    vr::VROverlayHandle_t h = vr::k_ulOverlayHandleInvalid;
    if (ov->CreateOverlay("gazepinch.calibration.dot", "Gaze calibration", &h) != vr::VROverlayError_None) {
        std::fprintf(stderr, "gazedot: CreateOverlay failed\n");
        vr::VR_Shutdown();
        return 3;
    }
    const auto dot = MakeDot(0.70f), small = MakeDot(0.95f);
    ov->SetOverlayRaw(h, (void *)dot.data(), kTex, kTex, 4);
    ov->SetOverlayWidthInMeters(h, 2 * kDistance * std::tan(kDotDeg / 2 * float(M_PI) / 180));
    ov->SetOverlaySortOrder(h, 200);

    // Can a background overlay app read controller (hand) buttons? Report it so gazecal can fall back to dwell.
    bool state_ok = false;
    for (vr::TrackedDeviceIndex_t i = 0; i < vr::k_unMaxTrackedDeviceCount; ++i)
        if (sys->GetTrackedDeviceClass(i) == vr::TrackedDeviceClass_Controller) {
            vr::VRControllerState_t st{};
            if (sys->GetControllerState(i, &st, sizeof st)) state_ok = true;
        }
    Out("ready %d", state_ok ? 1 : 0);

    bool pressed[vr::k_unMaxTrackedDeviceCount] = {};
    const uint64_t trigger = vr::ButtonMaskFromId(vr::k_EButton_SteamVR_Trigger);
    auto pulse_until = std::chrono::steady_clock::time_point{};
    std::string line;
    for (;;) {
        pollfd pfd{0, POLLIN, 0};
        if (poll(&pfd, 1, 5) > 0) {
            char buf[256];
            const ssize_t n = read(0, buf, sizeof buf);
            if (n <= 0) break;  // stdin closed
            line.append(buf, size_t(n));
            size_t nl;
            bool quit = false;
            while ((nl = line.find('\n')) != std::string::npos) {
                const std::string cmd = line.substr(0, nl);
                line.erase(0, nl + 1);
                float yaw = 0, pitch = 0;
                if (std::sscanf(cmd.c_str(), "show %f %f", &yaw, &pitch) == 2) {
                    vr::HmdMatrix34_t m = DotPose(yaw, pitch);
                    ov->SetOverlayTransformTrackedDeviceRelative(h, vr::k_unTrackedDeviceIndex_Hmd, &m);
                    ov->ShowOverlay(h);
                } else if (cmd == "hide") {
                    ov->HideOverlay(h);
                } else if (cmd == "pulse") {
                    ov->SetOverlayRaw(h, (void *)small.data(), kTex, kTex, 4);
                    pulse_until = std::chrono::steady_clock::now() + std::chrono::milliseconds(250);
                } else if (cmd == "quit") {
                    quit = true;
                }
            }
            if (quit) break;
        }
        if (pulse_until.time_since_epoch().count() && std::chrono::steady_clock::now() > pulse_until) {
            ov->SetOverlayRaw(h, (void *)dot.data(), kTex, kTex, 4);
            pulse_until = {};
        }
        vr::VREvent_t ev;
        bool vr_quit = false;
        while (sys->PollNextEvent(&ev, sizeof ev))
            if (ev.eventType == vr::VREvent_Quit) vr_quit = true;
        if (vr_quit) break;
        for (vr::TrackedDeviceIndex_t i = 0; i < vr::k_unMaxTrackedDeviceCount; ++i) {
            if (sys->GetTrackedDeviceClass(i) != vr::TrackedDeviceClass_Controller) continue;
            vr::VRControllerState_t st{};
            if (!sys->GetControllerState(i, &st, sizeof st)) continue;
            const bool down = (st.ulButtonPressed & trigger) != 0;
            if (down && !pressed[i])
                Out("press %u %d", i, int(sys->GetControllerRoleForTrackedDeviceIndex(i)));
            else if (!down && pressed[i])
                Out("release %u", i);
            pressed[i] = down;
        }
    }
    ov->DestroyOverlay(h);
    vr::VR_Shutdown();
    Out("bye");
    return 0;
}
