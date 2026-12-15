// handrec-panel: the SteamVR side of the Trolli Tools app (handrec.py). It owns two overlays:
//   - the dashboard tab "Trolli Tools" (menus; clicked with the hand laser while the tracker runs),
//   - a floating card in front of the head (the current shot while recording, when there is no hand laser).
// The app draws every picture as a PNG and sends one command per line on stdin; this helper answers on stdout.
//   stdin:  menu <png> | card <png> | card-hide | place | open | keepawake on|off | quit
//   stdout: ready | click <x> <y> (pixels, origin top left) | dashboard 1|0 | worn 1|0 | standby 1|0 |
//           activity <0-4> | keepawake <seconds before> <seconds now> | card <shown 0|1> <degrees from gaze, -1> |
//           error ... | bye
// "keepawake on" (only when asked; user OK needed): SteamVR's power/turnOffScreensTimeout goes up for the run, so a
// still head (sweeps) does not send the headset to standby, which switched the cameras off (Dec 15). The old value
// is kept in ~/.config/trolli-tools/keepawake.orig and put back on "off", on quit, and at the next start after a crash.
// "worn" comes from the headset's proximity sensor: the app starts heavy jobs (copies to the SD card) only when off.
// Pictures are loaded with SetOverlayFromFile only: SetOverlayRaw crashed vrcompositor on the Frame (gaze thread).
//   handrec-panel <width> <height> <icon.png>
//   handrec-panel --install <launcher>   register the tab with SteamVR so it starts with it (app key trolli.tools,
//                                        the same key and manifest file as the older gaze tab, which it replaces)
//   handrec-panel --uninstall            undo that
#include <openvr.h>
#include <poll.h>
#include <sys/stat.h>
#include <unistd.h>

#include <climits>
#include <chrono>
#include <cstdarg>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <string>
#include <thread>
#include <utility>

#include "panel_core.h"

namespace {

constexpr float kAwakeS = 1800.0f;

std::string orig_path() {
    const char* h = std::getenv("TROLLI_CONFIG");
    std::string d = h ? h : std::string(std::getenv("HOME") ? std::getenv("HOME") : "/tmp") + "/.config/trolli-tools";
    return d + "/keepawake.orig";
}

// Puts back the timeout saved by keep_awake(true); true if something was restored.
bool restore_awake() {
    FILE* f = std::fopen(orig_path().c_str(), "r");
    if (!f) return false;
    float v = 0;
    const int n = std::fscanf(f, "%f", &v);
    std::fclose(f);
    if (n == 1 && vr::VRSettings()) {
        vr::EVRSettingsError e = vr::VRSettingsError_None;
        vr::VRSettings()->SetFloat(vr::k_pch_Power_Section, vr::k_pch_Power_TurnOffScreensTimeout_Float, v, &e);
        if (e != vr::VRSettingsError_None) return false;
    }
    std::remove(orig_path().c_str());
    return n == 1;
}

// Raises the standby timeout; returns {before, now} (before < 0: could not read).
std::pair<float, float> keep_awake() {
    vr::EVRSettingsError e = vr::VRSettingsError_None;
    float before = vr::VRSettings()->GetFloat(vr::k_pch_Power_Section, vr::k_pch_Power_TurnOffScreensTimeout_Float, &e);
    if (e != vr::VRSettingsError_None) before = -1;
    if (before >= 0 && access(orig_path().c_str(), F_OK) != 0) {   // never overwrite a saved original
        FILE* f = std::fopen(orig_path().c_str(), "w");
        if (f) { std::fprintf(f, "%g\n", before); std::fclose(f); }
    }
    vr::VRSettings()->SetFloat(vr::k_pch_Power_Section, vr::k_pch_Power_TurnOffScreensTimeout_Float, kAwakeS, &e);
    float now = vr::VRSettings()->GetFloat(vr::k_pch_Power_Section, vr::k_pch_Power_TurnOffScreensTimeout_Float, &e);
    return {before, now};
}

constexpr const char* kKey = "trolli.tools";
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

std::string config_dir() {
    if (const char* c = std::getenv("TROLLI_CONFIG")) return c;
    const char* home = std::getenv("HOME");
    return std::string(home ? home : "/tmp") + "/.config/trolli-tools";
}

int install(const char* launcher) {
    vr::EVRInitError err = vr::VRInitError_None;
    vr::VR_Init(&err, vr::VRApplication_Utility);
    if (err != vr::VRInitError_None) {
        std::fprintf(stderr, "SteamVR not reachable: %s\n", vr::VR_GetVRInitErrorAsEnglishDescription(err));
        return 1;
    }
    const std::string dir = config_dir();
    ::mkdir(dir.c_str(), 0755);
    const std::string manifest = dir + "/trolli-tools.vrmanifest";
    auto* apps = vr::VRApplications();
    int rc = 0;
    if (launcher) {
        char real[PATH_MAX];
        if (!::realpath(launcher, real)) {
            std::fprintf(stderr, "no launcher at %s\n", launcher);
            vr::VR_Shutdown();
            return 1;
        }
        FILE* f = std::fopen(manifest.c_str(), "w");
        if (!f) {
            std::fprintf(stderr, "can't write %s\n", manifest.c_str());
            vr::VR_Shutdown();
            return 1;
        }
        std::fprintf(f,
                     "{\n  \"source\": \"builtin\",\n  \"applications\": [{\n"
                     "    \"app_key\": \"%s\",\n    \"launch_type\": \"binary\",\n"
                     "    \"binary_path_linux\": \"%s\",\n    \"arguments\": \"run\",\n"
                     "    \"is_dashboard_overlay\": true,\n"
                     "    \"strings\": {\"en_us\": {\"name\": \"Trolli Tools\",\n"
                     "      \"description\": \"Hand laser, gaze select, touch, hand tracking and training recordings\"}}\n"
                     "  }]\n}\n",
                     kKey, real);
        std::fclose(f);
        apps->RemoveApplicationManifest(manifest.c_str());   // an older gaze tab registered the same file
        vr::EVRApplicationError e = apps->AddApplicationManifest(manifest.c_str(), false);
        if (e == vr::VRApplicationError_None) e = apps->SetApplicationAutoLaunch(kKey, true);
        if (e != vr::VRApplicationError_None) {
            std::fprintf(stderr, "SteamVR said: %s\n", apps->GetApplicationsErrorNameFromEnum(e));
            rc = 1;
        } else {
            std::printf("registered: Trolli Tools starts with SteamVR (%s)\n", manifest.c_str());
        }
    } else {
        apps->SetApplicationAutoLaunch(kKey, false);
        apps->RemoveApplicationManifest(manifest.c_str());
        std::remove(manifest.c_str());
        std::printf("unregistered: Trolli Tools no longer starts with SteamVR\n");
    }
    vr::VR_Shutdown();
    return rc;
}

}  // namespace

int main(int argc, char** argv) {
    if (argc >= 3 && !std::strcmp(argv[1], "--install")) return install(argv[2]);
    if (argc >= 2 && !std::strcmp(argv[1], "--uninstall")) return install(nullptr);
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
    vr::VRApplications()->IdentifyApplication(uint32_t(::getpid()), kKey);   // started by the app, not by SteamVR
    vr::EVROverlayError oe = ov->CreateDashboardOverlay(kKey, "Trolli Tools", &dash, &thumb);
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
    oe = ov->CreateOverlay("trolli.tools.card", "Trolli Tools card", &card);
    if (oe == vr::VROverlayError_None) {
        ov->SetOverlayWidthInMeters(card, kCardWidthM);
        ov->SetOverlaySortOrder(card, 10);
    } else {
        say("error no card overlay: %s", ov->GetOverlayErrorNameFromEnum(oe));
    }
    say("ready");
    say("worn %d", vr::VRSystem()->GetTrackedDeviceActivityLevel(vr::k_unTrackedDeviceIndex_Hmd) ==
                           vr::k_EDeviceActivityLevel_UserInteraction ? 1 : 0);

    if (restore_awake()) say("keepawake restored");   // a run that crashed left the timeout raised
    std::string buf, line;
    bool card_wanted = false, card_placed = false, dash_was = false, quit = false, awake_on = false;
    int activity_was = -1, card_report_was = -1, ticks = 0;
    float card_pos[3] = {0.f, 0.f, 0.f};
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
                const vr::EVROverlayError fe = ov->SetOverlayFromFile(card, c.arg.c_str());
                if (fe != vr::VROverlayError_None) say("error card picture: %s", ov->GetOverlayErrorNameFromEnum(fe));
                card_wanted = true;
            } else if (c.verb == "card-hide" && card != vr::k_ulOverlayHandleInvalid) {
                card_wanted = card_placed = false;
                ov->HideOverlay(card);
            } else if (c.verb == "place") {
                card_placed = false;
            } else if (c.verb == "open") {
                ov->ShowDashboard(kKey);
            } else if (c.verb == "keepawake" && c.arg == "on") {
                const auto r = keep_awake();
                awake_on = true;
                say("keepawake %g %g", r.first, r.second);
            } else if (c.verb == "keepawake" && c.arg == "off") {
                restore_awake();
                awake_on = false;
                say("keepawake off");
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
                        for (int k = 0; k < 3; ++k) card_pos[k] = m[k][3];
                    }
                }
                if (card_placed && !ov->IsOverlayVisible(card)) ov->ShowOverlay(card);
            } else if (ov->IsOverlayVisible(card)) {
                ov->HideOverlay(card);
            }
            // "card <shown> <degrees from the gaze>": once a second while it should show (the dry run checks it).
            if (card_wanted && ++ticks % 33 == 0) {
                vr::TrackedDevicePose_t pose{};
                vr::VRSystem()->GetDeviceToAbsoluteTrackingPose(vr::TrackingUniverseStanding, 0.f, &pose, 1);
                const int shown = ov->IsOverlayVisible(card) ? 1 : 0;
                const int deg = pose.bPoseIsValid && card_placed
                                    ? int(handrec::view_angle(pose.mDeviceToAbsoluteTracking.m, card_pos)) : -1;
                const int report = shown * 1000 + (deg < 0 ? 999 : deg / 10);
                if (report != card_report_was || ticks % 330 == 0) say("card %d %d", shown, deg);
                card_report_was = report;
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
            if (sys.eventType == vr::VREvent_EnterStandbyMode) say("standby 1");
            if (sys.eventType == vr::VREvent_LeaveStandbyMode) say("standby 0");
            if (sys.eventType == vr::VREvent_Quit) {
                vr::VRSystem()->AcknowledgeQuit_Exiting();
                quit = true;
            }
        }
        const int act = int(vr::VRSystem()->GetTrackedDeviceActivityLevel(vr::k_unTrackedDeviceIndex_Hmd));
        if (act != activity_was) {
            say("activity %d", act);
            activity_was = act;
        }
        sleep_ms(30);
    }
    if (awake_on) restore_awake();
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
