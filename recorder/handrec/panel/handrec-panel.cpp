// handrec-panel: the SteamVR side of the hand recording app (handrec.py). It owns two overlays:
//   - a dashboard tab "Hand Recording" (menus; clicked with the hand laser while the tracker runs),
//   - a floating card in front of the head (the current shot while recording, when there is no hand laser).
// The app draws every picture as a PNG and sends one command per line on stdin; this helper answers on stdout.
//   stdin:  menu <png> | card <png> | card-hide | place | open | quit
//   stdout: ready | click <x> <y> (pixels, origin top left) | dashboard 1|0 | worn 1|0 | bye
// "worn" comes from the headset's proximity sensor: the app starts heavy jobs (copies to the SD card) only when off.
// Pictures are loaded with SetOverlayFromFile only: SetOverlayRaw crashed vrcompositor on the Frame (gaze thread).
//   handrec-panel <width> <height> <icon.png>
#include <openvr.h>
#include <poll.h>
#include <unistd.h>

#include <chrono>
#include <cstdarg>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <string>
#include <thread>

#include "panel_core.h"

namespace {

constexpr const char* kKey = "trolli.handrec";
constexpr float kDashWidthM = 2.0f, kCardWidthM = 1.0f, kCardDistM = 1.3f, kCardUpM = 0.08f;

void say(const char* fmt, ...) __attribute__((format(printf, 1, 2)));
void say(const char* fmt, ...) {
    va_list ap;
    va_start(ap, fmt);
    std::vprintf(fmt, ap);
    va_end(ap);
    std::putchar('\n');
    std::fflush(stdout);
}

void sleep_ms(int ms) { std::this_thread::sleep_for(std::chrono::milliseconds(ms)); }

// Reads whole lines from stdin without blocking. False once stdin is closed (the app is gone).
bool read_lines(std::string& buf, std::string& line, bool& have) {
    have = false;
    size_t nl = buf.find('\n');
    if (nl == std::string::npos) {
        pollfd p{0, POLLIN, 0};
        if (poll(&p, 1, 0) > 0) {
            char tmp[4096];
            ssize_t n = read(0, tmp, sizeof tmp);
            if (n <= 0) return false;
            buf.append(tmp, size_t(n));
        }
        nl = buf.find('\n');
    }
    if (nl != std::string::npos) {
        line = buf.substr(0, nl);
        buf.erase(0, nl + 1);
        have = true;
    }
    return true;
}

}  // namespace

int main(int argc, char** argv) {
    if (argc < 4) {
        std::fprintf(stderr, "usage: handrec-panel <width> <height> <icon.png>\n");
        return 2;
    }
    const int W = std::atoi(argv[1]), H = std::atoi(argv[2]);
    vr::EVRInitError err = vr::VRInitError_None;
    vr::VR_Init(&err, vr::VRApplication_Overlay);
    if (err != vr::VRInitError_None) {
        say("error SteamVR not reachable: %s", vr::VR_GetVRInitErrorAsEnglishDescription(err));
        return 1;
    }
    auto* ov = vr::VROverlay();
    vr::VROverlayHandle_t dash = vr::k_ulOverlayHandleInvalid, thumb = vr::k_ulOverlayHandleInvalid,
                          card = vr::k_ulOverlayHandleInvalid;
    vr::EVROverlayError oe = ov->CreateDashboardOverlay(kKey, "Hand Recording", &dash, &thumb);
    if (oe != vr::VROverlayError_None) {
        say("error no dashboard tab: %s (already running?)", ov->GetOverlayErrorNameFromEnum(oe));
        vr::VR_Shutdown();
        return 1;
    }
    ov->SetOverlayWidthInMeters(dash, kDashWidthM);
    ov->SetOverlayInputMethod(dash, vr::VROverlayInputMethod_Mouse);
    vr::HmdVector2_t scale{{float(W), float(H)}};
    ov->SetOverlayMouseScale(dash, &scale);
    ov->SetOverlayFromFile(thumb, argv[3]);
    oe = ov->CreateOverlay("trolli.handrec.card", "Hand Recording card", &card);
    if (oe == vr::VROverlayError_None) {
        ov->SetOverlayWidthInMeters(card, kCardWidthM);
        ov->SetOverlaySortOrder(card, 10);
    } else {
        say("error no card overlay: %s", ov->GetOverlayErrorNameFromEnum(oe));
    }
    say("ready");
    say("worn %d", vr::VRSystem()->GetTrackedDeviceActivityLevel(vr::k_unTrackedDeviceIndex_Hmd) ==
                           vr::k_EDeviceActivityLevel_UserInteraction ? 1 : 0);

    std::string buf, line;
    bool card_wanted = false, card_placed = false, dash_was = false, quit = false;
    while (!quit) {
        bool have = false;
        for (;;) {
            if (!read_lines(buf, line, have)) {  // the app closed our stdin: it is gone
                quit = true;
                break;
            }
            if (!have) break;
            const handrec::Command c = handrec::parse(line);
            if (c.verb == "menu" && !c.arg.empty()) {
                ov->SetOverlayFromFile(dash, c.arg.c_str());
            } else if (c.verb == "card" && !c.arg.empty() && card != vr::k_ulOverlayHandleInvalid) {
                ov->SetOverlayFromFile(card, c.arg.c_str());
                card_wanted = true;
            } else if (c.verb == "card-hide" && card != vr::k_ulOverlayHandleInvalid) {
                card_wanted = card_placed = false;
                ov->HideOverlay(card);
            } else if (c.verb == "place") {
                card_placed = false;
            } else if (c.verb == "open") {
                ov->ShowDashboard(kKey);
            } else if (c.verb == "quit") {
                quit = true;
            }
        }

        const bool dash_now = ov->IsDashboardVisible();
        if (dash_now != dash_was) {
            say("dashboard %d", dash_now ? 1 : 0);
            dash_was = dash_now;
        }
        if (card != vr::k_ulOverlayHandleInvalid) {
            // While the dashboard is open it shows the same card; the floating one would only stand in front of it.
            if (card_wanted && !dash_now) {
                if (!card_placed) {
                    vr::TrackedDevicePose_t pose{};
                    vr::VRSystem()->GetDeviceToAbsoluteTrackingPose(vr::TrackingUniverseStanding, 0.f, &pose, 1);
                    if (pose.bPoseIsValid) {
                        float m[3][4];
                        handrec::place_card(pose.mDeviceToAbsoluteTracking.m, kCardDistM, kCardUpM, m);
                        vr::HmdMatrix34_t t{};
                        std::memcpy(t.m, m, sizeof m);
                        ov->SetOverlayTransformAbsolute(card, vr::TrackingUniverseStanding, &t);
                        card_placed = true;
                    }
                }
                if (card_placed && !ov->IsOverlayVisible(card)) ov->ShowOverlay(card);
            } else if (ov->IsOverlayVisible(card)) {
                ov->HideOverlay(card);
            }
        }
        vr::VREvent_t ev{};
        while (ov->PollNextOverlayEvent(dash, &ev, sizeof ev)) {
            if (ev.eventType == vr::VREvent_MouseButtonDown && ev.data.mouse.button == vr::VRMouseButton_Left)
                say("click %d %d", int(ev.data.mouse.x + 0.5f), handrec::top_y(ev.data.mouse.y, H));
        }
        vr::VREvent_t sys{};
        while (vr::VRSystem() && vr::VRSystem()->PollNextEvent(&sys, sizeof sys)) {
            if (sys.trackedDeviceIndex == vr::k_unTrackedDeviceIndex_Hmd &&
                (sys.eventType == vr::VREvent_TrackedDeviceUserInteractionStarted ||
                 sys.eventType == vr::VREvent_TrackedDeviceUserInteractionEnded))
                say("worn %d", sys.eventType == vr::VREvent_TrackedDeviceUserInteractionStarted ? 1 : 0);
            if (sys.eventType == vr::VREvent_Quit) {
                vr::VRSystem()->AcknowledgeQuit_Exiting();
                quit = true;
            }
        }
        sleep_ms(30);
    }
    // Gentle teardown, as gazedot does it.
    if (card != vr::k_ulOverlayHandleInvalid) {
        ov->HideOverlay(card);
        sleep_ms(100);
        ov->DestroyOverlay(card);
    }
    ov->HideOverlay(dash);
    sleep_ms(150);
    ov->DestroyOverlay(dash);
    ov->DestroyOverlay(thumb);
    sleep_ms(150);
    vr::VR_Shutdown();
    say("bye");
    return 0;
}
