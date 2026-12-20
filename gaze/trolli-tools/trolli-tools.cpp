// trolli-tools: the "Trolli Tools" tab in the SteamVR menu. Three buttons:
//   Hand laser (UmeFrame's normal laser: turns the other two off), Gaze select (look + pinch, no beam) and
//   Touch (poke panels) are switches that can be on together; the hand laser is hidden while either is on.
// The choice goes to /dev/shm/trolli-mode (see umeframe/trolli_mode.h), which the UmeFrame driver,
// gazed and touchd read, and to ~/.config/trolli-tools/mode so it survives restarts. gazed's double
// blink also writes the file; this menu follows it.
//
//   trolli-tools                run the menu (SteamVR starts it itself once installed)
//   trolli-tools --install      register with SteamVR and start with it
//   trolli-tools --uninstall    undo that
//   trolli-tools --set hand|gaze|touch|gaze+touch   set the mode from a shell and quit (no SteamVR needed)
//   trolli-tools --minutes N    trial run: quit after N minutes and put the mode back to hand laser
//
// Pictures come from ui/ next to the binary and are loaded with SetOverlayFromFile only (raw uploads
// crashed the Frame's compositor). It never changes a SteamVR setting.
#include <openvr.h>

#include "trolli_tools_core.h"

#include <climits>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <string>
#include <thread>
#include <chrono>

namespace {

constexpr const char* kKey = "trolli.tools";

std::string exe_dir() {
    char buf[PATH_MAX];
    const ssize_t n = ::readlink("/proc/self/exe", buf, sizeof buf - 1);
    if (n <= 0) return ".";
    std::string p(buf, size_t(n));
    return p.substr(0, p.rfind('/'));
}

std::string config_dir() {
    // TT_CONFIG, then the old TROLLI_CONFIG (docs/SETTINGS.md)
    for (const char* n : {"TT_CONFIG", "TROLLI_CONFIG"})
        if (const char* c = std::getenv(n)) if (*c) return c;
    const char* home = std::getenv("HOME");
    return std::string(home ? home : "/tmp") + "/.config/trolli-tools";
}

std::string shm_path() {
    for (const char* n : {"TT_MODE_FILE", "TROLLI_MODE_FILE"})  // the old name still works
        if (const char* p = std::getenv(n)) if (*p) return p;
    return "/dev/shm/trolli-mode";
}

void sleep_ms(int ms) { std::this_thread::sleep_for(std::chrono::milliseconds(ms)); }

int install(bool on) {
    vr::EVRInitError err = vr::VRInitError_None;
    vr::VR_Init(&err, vr::VRApplication_Utility);
    if (err != vr::VRInitError_None) {
        std::fprintf(stderr, "SteamVR not reachable: %s\n", vr::VR_GetVRInitErrorAsEnglishDescription(err));
        return 1;
    }
    const std::string dir = config_dir();
    ::mkdir(dir.c_str(), 0755);
    const std::string manifest = dir + "/trolli-tools.vrmanifest";
    int rc = 0;
    if (on) {
        FILE* f = std::fopen(manifest.c_str(), "w");
        if (!f) {
            std::fprintf(stderr, "can't write %s\n", manifest.c_str());
            vr::VR_Shutdown();
            return 1;
        }
        std::fprintf(f,
                     "{\n  \"source\": \"builtin\",\n  \"applications\": [{\n"
                     "    \"app_key\": \"%s\",\n    \"launch_type\": \"binary\",\n"
                     "    \"binary_path_linux\": \"%s/trolli-tools\",\n    \"is_dashboard_overlay\": true,\n"
                     "    \"strings\": {\"en_us\": {\"name\": \"Trolli Tools\",\n"
                     "      \"description\": \"Hand laser, gaze select or touch\"}}\n  }]\n}\n",
                     kKey, exe_dir().c_str());
        std::fclose(f);
        auto* apps = vr::VRApplications();
        vr::EVRApplicationError e = apps->AddApplicationManifest(manifest.c_str(), false);
        if (e == vr::VRApplicationError_None) e = apps->SetApplicationAutoLaunch(kKey, true);
        if (e == vr::VRApplicationError_None) e = apps->LaunchDashboardOverlay(kKey);
        if (e != vr::VRApplicationError_None && e != vr::VRApplicationError_ApplicationAlreadyRunning) {
            std::fprintf(stderr, "SteamVR said: %s\n", apps->GetApplicationsErrorNameFromEnum(e));
            rc = 1;
        } else {
            std::printf("installed: Trolli Tools starts with SteamVR (%s)\n", manifest.c_str());
        }
    } else {
        auto* apps = vr::VRApplications();
        apps->SetApplicationAutoLaunch(kKey, false);
        apps->RemoveApplicationManifest(manifest.c_str());
        std::remove(manifest.c_str());
        std::printf("uninstalled (a running menu goes away at the next SteamVR start)\n");
    }
    vr::VR_Shutdown();
    return rc;
}

int run(double minutes) {
    const std::string ui = exe_dir() + "/ui/";
    trolli::ModeFile file;
    if (!file.open(shm_path(), config_dir() + "/mode")) {
        std::fprintf(stderr, "can't open %s\n", shm_path().c_str());
        return 1;
    }
    vr::EVRInitError err = vr::VRInitError_None;
    vr::VR_Init(&err, vr::VRApplication_Overlay);
    if (err != vr::VRInitError_None) {
        std::fprintf(stderr, "SteamVR not reachable: %s\n", vr::VR_GetVRInitErrorAsEnglishDescription(err));
        return 1;
    }
    auto* ov = vr::VROverlay();
    vr::VROverlayHandle_t main = vr::k_ulOverlayHandleInvalid, thumb = vr::k_ulOverlayHandleInvalid;
    vr::EVROverlayError oe = ov->CreateDashboardOverlay(kKey, "Trolli Tools", &main, &thumb);
    if (oe != vr::VROverlayError_None) {
        std::fprintf(stderr, "no dashboard tab: %s (already running?)\n", ov->GetOverlayErrorNameFromEnum(oe));
        vr::VR_Shutdown();
        return 1;
    }
    ov->SetOverlayWidthInMeters(main, 2.0f);
    ov->SetOverlayInputMethod(main, vr::VROverlayInputMethod_Mouse);
    vr::HmdVector2_t scale{{trolli::kW, trolli::kH}};
    ov->SetOverlayMouseScale(main, &scale);
    ov->SetOverlayFromFile(thumb, (ui + "icon.png").c_str());

    uint32_t shown = 99;
    bool quit = false;
    const auto deadline = std::chrono::steady_clock::now() +
                          std::chrono::milliseconds(minutes > 0 ? int64_t(minutes * 60000) : INT64_C(1) << 50);
    while (!quit) {
        if (std::chrono::steady_clock::now() >= deadline) {
            std::printf("trial time is up\n");
            file.set(0);  // back to the normal hand laser
            break;
        }
        const uint32_t m = file.mode();
        if (m != shown && m <= 3) {
            ov->SetOverlayFromFile(main, (ui + "mode-" + std::to_string(m) + ".png").c_str());
            std::printf("mode %s\n", trolli::kNames[m]);
            std::fflush(stdout);
            shown = m;
        }
        vr::VREvent_t ev{};
        while (ov->PollNextOverlayEvent(main, &ev, sizeof ev)) {
            if (ev.eventType == vr::VREvent_MouseButtonDown) {
                const int b = trolli::button_at(ev.data.mouse.x, ev.data.mouse.y);
                if (b >= 0) file.press(b);
            }
        }
        vr::VREvent_t sys{};
        while (vr::VRSystem() && vr::VRSystem()->PollNextEvent(&sys, sizeof sys)) {
            if (sys.eventType == vr::VREvent_Quit) {
                vr::VRSystem()->AcknowledgeQuit_Exiting();
                quit = true;
            }
        }
        sleep_ms(50);
    }
    // Gentle teardown, as gazedot does it.
    ov->HideOverlay(main);
    sleep_ms(150);
    ov->DestroyOverlay(main);
    ov->DestroyOverlay(thumb);
    sleep_ms(150);
    vr::VR_Shutdown();
    return 0;
}

}  // namespace

int main(int argc, char** argv) {
    if (argc >= 2 && !std::strcmp(argv[1], "--install")) return install(true);
    if (argc >= 2 && !std::strcmp(argv[1], "--uninstall")) return install(false);
    if (argc >= 3 && !std::strcmp(argv[1], "--set")) {
        trolli::ModeFile file;
        if (!file.open(shm_path(), config_dir() + "/mode")) return 1;
        for (uint32_t i = 0; i < 4; ++i)
            if (!std::strcmp(argv[2], trolli::kNames[i])) {
                file.set(i);
                std::printf("mode %s\n", trolli::kNames[i]);
                return 0;
            }
        std::fprintf(stderr, "use hand, gaze, touch or gaze+touch\n");
        return 2;
    }
    if (argc >= 3 && !std::strcmp(argv[1], "--minutes")) {
        const double m = std::atof(argv[2]);
        if (m > 0) return run(m);
    }
    if (argc >= 2) {
        std::fprintf(stderr, "usage: trolli-tools [--install | --uninstall | --set hand|gaze|touch|gaze+touch | --minutes N]\n");
        return 2;
    }
    return run(0);
}
