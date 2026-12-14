// gazehit: measures how far away the SteamVR panel you're looking at is, so the gaze laser can start just in
// front of it and no beam shows (Frametop's trick). Writes /dev/shm/gazepinch-hit (umeframe/gaze_hit.h).
//
// Light on SteamVR by design (a heavy overlay scan once froze head tracking and passthrough):
//   - does nothing at all unless Trolli Tools is in Gaze select;
//   - looks overlays up only by a short list of known keys, every 5 s;
//   - checks which of them are visible once a second;
//   - 30 times a second: one pose call plus one intersection per visible overlay (usually 1 or 2).
//
//   - connects only once vrcompositor has been up 15 s, leaves on SteamVR's quit, waits for the next start.
//
//   gazehit [--minutes N] [--print]     N > 0: quit after N minutes (trial runs)
#include <openvr.h>

#include "../umeframe/gaze_hit.h"
#include "../umeframe/gaze_ray.h"
#include "../umeframe/trolli_mode.h"

#include <chrono>
#include <cmath>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <string>
#include <thread>
#include <vector>

#include <dirent.h>
#include <fstream>
#include <sstream>

namespace {

// Steam menu (seen on the Frame), desktop/big picture views, keyboards, and our own tabs.
const char* const kKeys[] = {
    "system.systemui",       "system.dashboard",  "system.vrdashboard", "valve.steam.desktop",
    "valve.steam.bigpicture", "system.keyboard",  "valve.steam.keyboard", "trolli.tools",
};

struct Known {
    vr::VROverlayHandle_t h = vr::k_ulOverlayHandleInvalid;
    bool visible = false;
};

void sleep_ms(int ms) { std::this_thread::sleep_for(std::chrono::milliseconds(ms)); }

// The running vrcompositor's pid and how long it has been up (s), or 0 when there is none. Used to connect only
// to a SteamVR that has finished starting, and never to one that is shutting down.
int compositor(double& age_s) {
    DIR* d = ::opendir("/proc");
    if (!d) return 0;
    int found = 0;
    while (dirent* e = ::readdir(d)) {
        const int pid = std::atoi(e->d_name);
        if (pid <= 0) continue;
        std::ifstream c(std::string("/proc/") + e->d_name + "/comm");
        std::string comm;
        if (!std::getline(c, comm) || comm != "vrcompositor") continue;
        std::ifstream st(std::string("/proc/") + e->d_name + "/stat");
        std::string line;
        std::getline(st, line);
        const auto close = line.rfind(')');
        if (close == std::string::npos) continue;
        std::istringstream rest(line.substr(close + 2));
        std::string f;
        if (!(rest >> f) || f == "Z" || f == "X") continue;  // field 3: state; a dying compositor doesn't count
        for (int i = 4; i <= 22 && rest >> f; ++i) {}  // field 22: start time in clock ticks since boot
        double up = 0;
        std::ifstream("/proc/uptime") >> up;
        age_s = up - std::atof(f.c_str()) / double(::sysconf(_SC_CLK_TCK));
        found = pid;
        break;
    }
    ::closedir(d);
    return found;
}

}  // namespace

using clock_t_ = std::chrono::steady_clock;

// One connection to SteamVR: returns when SteamVR quits (after acknowledging it) or the trial time is up.
bool session(gazepinch::HitWriter& out, double minutes, bool print, clock_t_::time_point start, bool& timed_out) {
    using clock = clock_t_;
    vr::EVRInitError err = vr::VRInitError_None;
    vr::VR_Init(&err, vr::VRApplication_Background);
    if (err != vr::VRInitError_None) {
        std::fprintf(stderr, "gazehit: SteamVR not reachable: %s\n", vr::VR_GetVRInitErrorAsEnglishDescription(err));
        return false;
    }
    auto* ov = vr::VROverlay();
    auto* sys = vr::VRSystem();
    trolli::ModeReader mode;
    gazepinch::RayReader rays;
    std::vector<Known> known(sizeof kKeys / sizeof *kKeys);

    auto next_lookup = start, next_vis = start;
    bool quit = false;
    while (!quit) {
        const auto now = clock::now();
        if (minutes > 0 && now - start > std::chrono::duration<double>(minutes * 60)) {
            timed_out = true;
            break;
        }
        vr::VREvent_t ev{};
        while (sys->PollNextEvent(&ev, sizeof ev))
            if (ev.eventType == vr::VREvent_Quit) {
                sys->AcknowledgeQuit_Exiting();
                quit = true;
            }
        if (quit) break;  // no more overlay calls once SteamVR is going down
        if (mode.mode() != trolli::Mode::Gaze) {  // idle: no SteamVR calls
            out.write(false, 0);
            sleep_ms(250);
            continue;
        }
        if (now >= next_lookup) {
            for (size_t i = 0; i < known.size(); ++i) {
                vr::VROverlayHandle_t h = vr::k_ulOverlayHandleInvalid;
                known[i].h = ov->FindOverlay(kKeys[i], &h) == vr::VROverlayError_None ? h : vr::k_ulOverlayHandleInvalid;
            }
            next_lookup = now + std::chrono::seconds(5);
            next_vis = now;
        }
        if (now >= next_vis) {
            for (auto& k : known) k.visible = k.h != vr::k_ulOverlayHandleInvalid && ov->IsOverlayVisible(k.h);
            next_vis = now + std::chrono::seconds(1);
        }
        bool hit = false;
        float best = 1e9f;
        gazepinch::Ray ray;
        if (rays.latest(ray)) {
            vr::TrackedDevicePose_t pose{};
            sys->GetDeviceToAbsoluteTrackingPose(vr::TrackingUniverseStanding, 0, &pose, 1);
            if (pose.bPoseIsValid) {
                const auto& m = pose.mDeviceToAbsoluteTracking.m;
                const float y = ray.yaw * float(M_PI) / 180, p = ray.pitch * float(M_PI) / 180;
                const float d[3] = {-std::sin(y) * std::cos(p), std::sin(p), -std::cos(y) * std::cos(p)};
                vr::VROverlayIntersectionParams_t ip{};
                for (int r = 0; r < 3; ++r) {
                    ip.vSource.v[r] = m[r][3];
                    ip.vDirection.v[r] = m[r][0] * d[0] + m[r][1] * d[1] + m[r][2] * d[2];
                }
                ip.eOrigin = vr::TrackingUniverseStanding;
                for (auto& k : known) {
                    if (!k.visible) continue;
                    vr::VROverlayIntersectionResults_t res{};
                    if (ov->ComputeOverlayIntersection(k.h, &ip, &res) && res.fDistance > 0 && res.fDistance < best) {
                        best = res.fDistance;
                        hit = true;
                    }
                }
            }
        }
        out.write(hit, hit ? best : 0);
        if (print) std::printf(hit ? "hit %.3f m\n" : "none\n", best), std::fflush(stdout);
        sleep_ms(33);
    }
    out.write(false, 0);
    vr::VR_Shutdown();  // no overlays of our own, so nothing to tear down first
    return true;
}

int main(int argc, char** argv) {
    double minutes = 0;
    bool print = false;
    for (int i = 1; i < argc; ++i) {
        if (!std::strcmp(argv[i], "--minutes") && i + 1 < argc) minutes = std::atof(argv[++i]);
        else if (!std::strcmp(argv[i], "--print")) print = true;
        else {
            std::fprintf(stderr, "usage: gazehit [--minutes N] [--print]\n");
            return 2;
        }
    }
    gazepinch::HitWriter out;
    if (!out.open()) {
        std::fprintf(stderr, "gazehit: can't write %s\n", gazepinch::HitReader::kPath);
        return 1;
    }
    out.write(false, 0);
    using clock = clock_t_;
    const auto start = clock::now();
    bool timed_out = false;
    while (!timed_out) {
        if (minutes > 0 && clock::now() - start > std::chrono::duration<double>(minutes * 60)) break;
        // Connect only to a compositor that has been up 15 s, and after a session wait for it to be gone.
        double age = 0;
        const int pid = compositor(age);
        if (!pid || age < 15) {
            sleep_ms(2000);
            continue;
        }
        if (!session(out, minutes, print, start, timed_out)) {
            sleep_ms(10000);
            continue;
        }
        while (!timed_out && compositor(age) == pid) sleep_ms(1000);
    }
    out.write(false, 0);
    return 0;
}
