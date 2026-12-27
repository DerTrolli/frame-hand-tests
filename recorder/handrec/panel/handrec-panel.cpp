// handrec-panel: the SteamVR side of the Trolli Tools app (handrec.py). It owns two overlays:
//   - the dashboard tab "Trolli Tools" (menus; clicked with the hand laser while the tracker runs),
//   - a floating card in front of the head (the current shot while recording, when there is no hand laser).
// The app draws every picture as a PNG and sends one command per line on stdin; this helper answers on stdout.
//   stdin:  menu <png> | card <png> | card-hide | cams <png> <metres above the card, - below> [<metres right, - left>] | cams-hide | place | distance <m> | keyboard <pN|room> [name] | open | keepawake on|off |
//           ghost-shapes <file> | ghost on|off | ghost-recenter | ghost <L|R> hide |
//           ghost <L|R> <glide_s> <shape> <v|b> <px> <py> <pz> <qw> <qx> <qy> <qz> |
//           screen <level 0..1> <seconds> | screen-quick <level> (0.3 s, 4 s apart, 6 per showing) | screen-off <seconds> | alive (or screen-alive) | screen-renew |
//           dot-file <ring.rgba> | dot <yaw deg> <pitch deg> <metres> <grow s> | dot-hide |
//           eyecard <card.rgba> <yaw deg> <pitch deg> <metres> <dx m> <dy m> | eyecard-hide | readback | quit
//   stdout: ready | click <x> <y> (pixels, origin top left) | dashboard 1|0 | worn 1|0 | standby 1|0 |
//           activity <0-4> | moving | keepawake <seconds before> <seconds now> | card <shown 0|1> <degrees from gaze, -1> |
//           ghost <n> shapes | screen <level> <opacity> <CLOCK_MONOTONIC ns> | screen off <why> <ns> |
//           dot <yaw> <pitch> <ns shown> | dot off <why> <ns> | ipd <metres> (at start and on every change) |
//           eyecard <yaw> <pitch> <ns shown> | eyecard off <why> <ns> | error ... | bye
//           readback <screen|eyecard|dot> visible= alpha= level= width= sort= device= dist= x= y= z= err= | readback end <ns>
//           (answer to the "readback" command: SteamVR's own view of the eye overlays, for eyes --look-check)
// The eye card (eye run V2): the hand card's picture on its own head-fixed overlay (same width and opacity), placed
// with handrec::eyecard_transform so the eye drawing's middle (dx, dy metres from the card's centre) is at the asked
// angle. GL only; the same lifetime rules as the dot (alive, 30 minutes, quit/EOF/signal); no input on it.
// The gaze dot (eye run, GAZE-DOTS-SPEC): a ring fixed to the head (handrec::dot_transform), its picture loaded once
// ("dot-file", GL), then only moved. Same rules as the screen: hidden at once on quit, EOF, a signal, 2 s without a
// line, 30 minutes; no input on it (no laser click can reach SteamVR's calibration from it).
// The screen (eye screen test, Dec 25): a plain head-fixed overlay over the whole view; grey level and opacity only
// glide, at least 3 s per full step (handrec::ScreenGlide). It hides at once on quit, stdin EOF, a signal, or after
// 30 minutes shown; 2 s without a screen line ("screen-alive", the recorder hangs) it fades out over 3 s (Dec 27, the
// eye runs' grey surround: no hard cut to a bright scene). On quit, stdin EOF (the recorder was killed) or a signal it
// also fades out over 3 s before the panel ends (ScreenGlide::end_fade), unless SteamVR itself is quitting. Its colour is SetOverlayColor on one small white
// GL texture loaded once; without GL there is no screen ("error screen ...").
// The ghost (docs/GHOST-HAND.md): two see-through guide hands drawn by fht_handview from UDP packets to 127.0.0.1:27873
// (HANDREC_GHOST_PORT overrides the port, for tests). A sender thread owns the timing (60 Hz while something glides,
// 10 Hz otherwise); the main loop only hands it commands and the head pose. "ghost off", quit, stdin EOF and signals
// all end with one valid=0 per hand that was showing.
// "keepawake on" (only when asked; user OK needed): SteamVR's power/turnOffScreensTimeout goes up for the run, so a
// still head (sweeps) does not send the headset to standby, which switched the cameras off (Dec 15). The old value
// is kept in ~/.config/trolli-tools/keepawake.orig and put back on "off", on quit, and at the next start after a crash.
// "worn" comes from the headset's proximity sensor: the app starts heavy jobs (copies to the SD card) only when off.
// Pictures: raw RGBA files (.rgba) go into OpenGL textures (SetOverlayTexture: no blink on update); PNG files, or
// everything when EGL/GL are missing, are loaded with SetOverlayFromFile. Never SetOverlayRaw: it crashed vrcompositor
// on the Frame (gaze thread). Says "gl 1" or "gl 0 <why>" after "ready"; HANDREC_NO_GL=1 forces files.
//   handrec-panel <width> <height> <icon.png>
//   handrec-panel --install <launcher>   register the tab with SteamVR so it starts with it (app key trolli.tools,
//                                        the same key and manifest file as the older gaze tab, which it replaces)
//   handrec-panel --uninstall            undo that
//   handrec-panel --ghost-demo <shapes> <script> <seconds>
//                                        play a timed script ("<t> <ghost line>" per line) on the ghost hands for at most
//                                        min(seconds, 60) s, then hide them and exit (no overlays: a background app)
#include <openvr.h>
#include <arpa/inet.h>
#include <netinet/in.h>
#include <poll.h>
#include <signal.h>
#include <sys/socket.h>
#include <sys/stat.h>
#include <time.h>
#include <unistd.h>

#include <algorithm>
#include <atomic>
#include <climits>
#include <condition_variable>
#include <cmath>
#include <chrono>
#include <cstdarg>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <fstream>
#include <mutex>
#include <string>
#include <thread>
#include <utility>
#include <vector>

#include "ghost_core.h"
#include "gl_texture.h"
#include "panel_core.h"

namespace {

constexpr float kAwakeS = 1800.0f;

std::string orig_path() {
    const char* h = std::getenv("TT_CONFIG");      // docs/SETTINGS.md: TT_ first, old name still read
    if (!h || !*h) h = std::getenv("TROLLI_CONFIG");
    std::string d = h && *h ? h : std::string(std::getenv("HOME") ? std::getenv("HOME") : "/tmp") + "/.config/trolli-tools";
    return d + "/keepawake.orig";
}

volatile sig_atomic_t g_stop = 0;   // SIGTERM/SIGINT/SIGHUP: leave the loop, restore, tear down (systemctl stop)
void on_signal(int) { g_stop = 1; }

float screens_timeout() {
    vr::EVRSettingsError e = vr::VRSettingsError_None;
    const float v = vr::VRSettings()->GetFloat(vr::k_pch_Power_Section, vr::k_pch_Power_TurnOffScreensTimeout_Float, &e);
    return e == vr::VRSettingsError_None ? v : -1.f;
}

// Puts the screen-off timeout back: the key is removed (SteamVR's default again), and only an explicit older value
// that differs from the default is written back. Also repairs a leak without a saved value (the timeout still at
// our kAwakeS, Dec 15 run B2). Returns true if something was changed.
bool restore_awake() {
    if (!vr::VRSettings()) return false;
    float v = -1.f;
    bool saved = false;
    if (FILE* f = std::fopen(orig_path().c_str(), "r")) {
        saved = std::fscanf(f, "%f", &v) == 1;
        std::fclose(f);
    }
    const float now = screens_timeout();
    if (!saved && std::fabs(now - kAwakeS) > 0.5f) {
        std::remove(orig_path().c_str());
        return false;                                        // nothing of ours to undo
    }
    vr::EVRSettingsError e = vr::VRSettingsError_None;
    vr::VRSettings()->RemoveKeyInSection(vr::k_pch_Power_Section, vr::k_pch_Power_TurnOffScreensTimeout_Float, &e);
    const float def = screens_timeout();
    if (saved && v >= 0 && std::fabs(v - def) > 0.01f && std::fabs(v - kAwakeS) > 0.5f) {
        vr::VRSettings()->SetFloat(vr::k_pch_Power_Section, vr::k_pch_Power_TurnOffScreensTimeout_Float, v, &e);
        if (e != vr::VRSettingsError_None) return false;
    }
    std::remove(orig_path().c_str());
    return true;
}

// Raises the standby timeout; returns {before, now} (before < 0: could not read, nothing changed). The old value is
// saved first; if it cannot be saved, nothing is changed (the restore must always be possible).
std::pair<float, float> keep_awake(float seconds = kAwakeS) {
    const float before = screens_timeout();
    if (before < 0) return {-1.f, -1.f};
    if (access(orig_path().c_str(), F_OK) != 0) {          // never overwrite a saved original
        const std::string dir = orig_path().substr(0, orig_path().rfind('/'));
        for (size_t i = 1; i <= dir.size(); ++i)            // mkdir -p
            if (i == dir.size() || dir[i] == '/') mkdir(dir.substr(0, i).c_str(), 0755);
        FILE* f = std::fopen(orig_path().c_str(), "w");
        if (!f) return {before, -1.f};
        std::fprintf(f, "%g\n", before);
        std::fclose(f);
    }
    vr::EVRSettingsError e = vr::VRSettingsError_None;
    vr::VRSettings()->SetFloat(vr::k_pch_Power_Section, vr::k_pch_Power_TurnOffScreensTimeout_Float, seconds, &e);
    return {before, screens_timeout()};
}

int restore_only() {
    vr::EVRInitError err = vr::VRInitError_None;
    vr::VR_Init(&err, vr::VRApplication_Utility);
    if (err != vr::VRInitError_None) {
        std::printf("keepawake restore: SteamVR not reachable (%s); the next start restores it\n",
                    vr::VR_GetVRInitErrorAsEnglishDescription(err));
        return 1;
    }
    const bool changed = restore_awake();
    std::printf("keepawake restore: %s, screen-off timeout now %g s\n", changed ? "restored" : "nothing to restore",
                screens_timeout());
    vr::VR_Shutdown();
    return 0;
}

// --keep-awake SECONDS: raise the screen-off timeout outside a run (installs on the desk, Dec 18), saved like a run's
// raise, so --restore-awake (or the panel's next start) puts it back. 60..3600 s.
int raise_only(const char* arg) {
    const float s = std::strtof(arg, nullptr);
    if (!(s >= 60.f && s <= 3600.f)) {
        std::printf("keepawake raise: give 60 to 3600 seconds\n");
        return 2;
    }
    vr::EVRInitError err = vr::VRInitError_None;
    vr::VR_Init(&err, vr::VRApplication_Utility);
    if (err != vr::VRInitError_None) {
        std::printf("keepawake raise: SteamVR not reachable (%s)\n", vr::VR_GetVRInitErrorAsEnglishDescription(err));
        return 1;
    }
    const auto r = keep_awake(s);
    std::printf("keepawake raise: screen-off timeout %g s -> %g s%s\n", r.first, r.second,
                r.second < 0 ? " (NOT changed: the original could not be saved)" : "");
    vr::VR_Shutdown();
    return r.second < 0 ? 1 : 0;
}

constexpr const char* kKey = "trolli.tools";
constexpr float kDashWidthM = 2.0f, kCardWidthM = 1.0f, kCardDistM = 1.3f, kCardUpM = -0.04f, kCardAlpha = 0.85f;
// Eye level (0.22 m up was too high, B4) and a little see-through so the hands behind it show (B3).

void say(const char* fmt, ...) __attribute__((format(printf, 1, 2)));
bool g_stdout_gone = false;     // the recorder's pipe has no reader (it was killed): lines go to stderr
void say(const char* fmt, ...) {
    char small[512];
    va_list ap;
    va_start(ap, fmt);
    const int n = std::vsnprintf(small, sizeof small, fmt, ap);
    va_end(ap);
    std::string text;
    if (n >= int(sizeof small)) {
        text.resize(size_t(n) + 1);
        va_start(ap, fmt);
        std::vsnprintf(&text[0], text.size(), fmt, ap);
        va_end(ap);
        text.resize(size_t(n));
    } else {
        text = n > 0 ? small : "";
    }
    handrec::emit_line(stdout, stderr, g_stdout_gone, text.c_str());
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
    for (const char* n : {"TT_CONFIG", "TROLLI_CONFIG"})      // docs/SETTINGS.md: TT_ first, old name still read
        if (const char* c = std::getenv(n); c && *c) return c;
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

// The ghost hands' sender. One mutex guards the ghost state; the thread ticks it (anchor, glides, what to send) and
// sends the packets, so a slow main loop (a picture upload) never stalls the 60 Hz stream or its 10 Hz keep-alive.
// No OpenVR call is made here: the main thread reads the head pose and hands it over.
class GhostSender {
public:
    GhostSender() {
        int port = ghost::kPort;
        if (const char* e = std::getenv("HANDREC_GHOST_PORT")) {
            const long v = std::strtol(e, nullptr, 10);
            if (v > 0 && v < 65536) port = int(v);
        }
        fd_ = ::socket(AF_INET, SOCK_DGRAM, 0);
        to_.sin_family = AF_INET;
        to_.sin_port = htons(uint16_t(port));
        inet_pton(AF_INET, "127.0.0.1", &to_.sin_addr);
        th_ = std::thread([this] { run(); });
    }
    ~GhostSender() { stop(); }
    GhostSender(const GhostSender&) = delete;
    GhostSender& operator=(const GhostSender&) = delete;

    std::vector<std::string> command(const std::string& line) {
        const ghost::Cmd c = ghost::parse_command(line);
        if (c.verb == ghost::Verb::Shapes) {   // read and parse without the lock: a slow disk must not stall the stream
            ghost::ShapeLib fresh;
            std::vector<std::string> errors, say;
            std::string why;
            const bool ok = ghost::load_shape_file(c.text, fresh, errors, why);
            std::lock_guard<std::mutex> lk(m_);
            return g_.install_shapes(c.text, ok, why, fresh, errors);
        }
        std::vector<std::string> say;
        {
            std::lock_guard<std::mutex> lk(m_);
            say = g_.command(line);
        }
        cv_.notify_one();   // the thread re-reads its next due time
        return say;
    }
    bool on() {
        std::lock_guard<std::mutex> lk(m_);
        return g_.on;
    }
    bool head_rel(double& yaw, double& pitch, ghost::Vec3& pos) {
        std::lock_guard<std::mutex> lk(m_);
        return g_.head_rel(yaw, pitch, pos);
    }
    void set_head(const float m[3][4]) {
        bool wake;
        {
            std::lock_guard<std::mutex> lk(m_);
            wake = g_.set_head(ghost::head_from_matrix(m));   // ignored while off, and when not a usable pose
        }
        if (wake) cv_.notify_one();                 // only the first pose; later ones are read at the next tick
    }
    // Both hands off (those that were showing), then the thread ends. Safe to call twice.
    void stop() {
        if (!th_.joinable()) return;
        {
            std::lock_guard<std::mutex> lk(m_);
            quit_ = true;
        }
        cv_.notify_one();
        th_.join();
        std::vector<ghost::HandPacket> out;
        {
            std::lock_guard<std::mutex> lk(m_);
            g_.shutdown(out);
        }
        for (const auto& p : out) send(p);
        if (fd_ >= 0) ::close(fd_);
        fd_ = -1;
    }

private:
    static double now_s() {
        return std::chrono::duration<double>(std::chrono::steady_clock::now().time_since_epoch()).count();
    }
    void send(const ghost::HandPacket& p) {
        if (fd_ >= 0) ::sendto(fd_, &p, sizeof p, 0, reinterpret_cast<const sockaddr*>(&to_), sizeof to_);   // a lost one is fine
    }
    void run() {
        std::vector<ghost::HandPacket> out;
        std::unique_lock<std::mutex> lk(m_);
        while (!quit_) {
            out.clear();
            g_.tick(now_s(), nullptr, out);
            const double wait = g_.wait();
            if (!out.empty()) {
                lk.unlock();
                for (const auto& p : out) send(p);
                lk.lock();
                continue;   // a command may have come in meanwhile: look again before sleeping
            }
            // Sleep until the next packet is due, or for ever when nothing can be due (off, no head, no hand); a command,
            // a head pose or stop() wakes the thread. A wake-up with nothing due just goes round again.
            if (std::isfinite(wait))
                cv_.wait_for(lk, std::chrono::duration<double>(std::min(std::max(wait, 0.0003), 3600.0)));
            else
                cv_.wait(lk);
        }
    }
    std::mutex m_;
    std::condition_variable cv_;
    ghost::Ghost g_;
    bool quit_ = false;   // under m_
    int fd_ = -1;
    sockaddr_in to_{};
    std::thread th_;
};

// The head in the viewer's space (TrackingUniverseRawAndUncalibrated; the card uses Standing, the two differ).
bool feed_head(GhostSender& gs) {
    vr::TrackedDevicePose_t pose{};
    vr::VRSystem()->GetDeviceToAbsoluteTrackingPose(vr::TrackingUniverseRawAndUncalibrated, 0.f, &pose, 1);
    if (!pose.bPoseIsValid) return false;
    gs.set_head(pose.mDeviceToAbsoluteTracking.m);
    return true;
}

// True once SteamVR asked its applications to quit.
bool vr_quit_requested() {
    vr::VREvent_t ev;
    bool quit = false;
    while (vr::VRSystem()->PollNextEvent(&ev, sizeof ev))
        if (ev.eventType == vr::VREvent_Quit) quit = true;
    return quit;
}

// --ghost-demo: plays a timed script on the ghost for a look from inside the headset, then hides it and exits.
int ghost_demo(const char* shapes, const char* script, const char* seconds_arg) {
    double seconds = 0;
    if (!ghost::to_number(seconds_arg, seconds) || seconds <= 0) {
        std::fprintf(stderr, "ghost-demo: <seconds> must be a positive number, got '%s'\n", seconds_arg);
        return 2;
    }
    seconds = std::min(seconds, 60.0);   // a demo never runs longer than a minute
    std::vector<ghost::Timed> steps;
    {
        std::ifstream f(script);
        if (!f) {
            std::fprintf(stderr, "ghost-demo: cannot read %s\n", script);
            return 2;
        }
        std::string raw;
        int n = 0, bad = 0;
        double last = 0;
        while (std::getline(f, raw)) {
            ++n;
            ghost::Timed t;
            bool skip = false;
            std::string why;
            if (!ghost::parse_timed(raw, t, skip, why) || (!skip && (t.dump || t.t < last))) {
                std::fprintf(stderr, "ghost-demo: %s line %d: %s\n", script, n,
                             why.empty() ? "dump lines and times going back are not allowed" : why.c_str());
                ++bad;
                continue;
            }
            if (skip) continue;
            const ghost::Cmd c = ghost::parse_command(t.line);
            if (c.verb == ghost::Verb::None || c.verb == ghost::Verb::Error) {
                std::fprintf(stderr, "ghost-demo: %s line %d: %s\n", script, n,
                             c.verb == ghost::Verb::None ? "not a ghost line" : c.text.c_str());
                ++bad;
                continue;
            }
            last = t.t;
            steps.push_back(t);
        }
        if (bad) return 2;
    }
    {   // look at the shapes before touching SteamVR: a typo should not cost a headset session
        ghost::ShapeLib lib;
        std::vector<std::string> errors;
        std::string why;
        if (!ghost::load_shape_file(shapes, lib, errors, why) || lib.size() == 0 || !errors.empty()) {
            std::fprintf(stderr, "ghost-demo: %s\n", why.empty() ? (errors.empty() ? "no shapes" : errors[0].c_str()) : why.c_str());
            return 2;
        }
    }
    vr::EVRInitError err = vr::VRInitError_None;
    vr::VR_Init(&err, vr::VRApplication_Background);
    if (err != vr::VRInitError_None) {
        say("error SteamVR not reachable: %s", vr::VR_GetVRInitErrorAsEnglishDescription(err));
        return 1;
    }
    {
        GhostSender gs;
        for (const auto& l : gs.command(std::string("ghost-shapes ") + shapes)) say("%s", l.c_str());
        // "ghost on" only once the headset has a valid pose, so the anchor starts at the eyes and not at a guess
        gs.command("ghost on");
        const auto tw = std::chrono::steady_clock::now();
        bool head_ok = false, quit_req = false;
        while (!g_stop && !quit_req && !(head_ok = feed_head(gs))) {
            quit_req = vr_quit_requested();
            if (std::chrono::steady_clock::now() - tw > std::chrono::seconds(30)) break;
            sleep_ms(10);
        }
        if (!head_ok) {
            if (!g_stop && !quit_req) say("error ghost-demo: no valid head pose");
            gs.command("ghost off");
            gs.stop();
            vr::VR_Shutdown();
            say("bye");
            return g_stop || quit_req ? 0 : 1;
        }
        say("ready");
        const auto t0 = std::chrono::steady_clock::now();
        size_t next = 0;
        for (;;) {
            const double t = std::chrono::duration<double>(std::chrono::steady_clock::now() - t0).count();
            if (g_stop || t >= seconds || vr_quit_requested()) break;
            feed_head(gs);
            while (next < steps.size() && steps[next].t <= t) {
                for (const auto& l : gs.command(steps[next].line)) say("%s", l.c_str());
                ++next;
            }
            sleep_ms(10);
        }
        gs.command("ghost off");
        gs.stop();   // valid = 0 for each hand showing
    }
    vr::VR_Shutdown();
    say("bye");
    return 0;
}

}  // namespace

int main(int argc, char** argv) {
    if (argc >= 3 && !std::strcmp(argv[1], "--install")) return install(argv[2]);
    if (argc >= 2 && !std::strcmp(argv[1], "--uninstall")) return install(nullptr);
    if (argc >= 2 && !std::strcmp(argv[1], "--restore-awake")) return restore_only();
    if (argc >= 2 && !std::strcmp(argv[1], "--worn")) {
        // One line "worn 1|0" and out: a background client, no overlay of any kind (nothing for SteamVR's menu to load).
        vr::EVRInitError werr = vr::VRInitError_None;
        vr::VR_Init(&werr, vr::VRApplication_Background);
        if (werr != vr::VRInitError_None) {
            std::printf("error SteamVR not reachable: %s\n", vr::VR_GetVRInitErrorAsEnglishDescription(werr));
            return 1;
        }
        std::printf("worn %d\n", vr::VRSystem()->GetTrackedDeviceActivityLevel(vr::k_unTrackedDeviceIndex_Hmd) ==
                                     vr::k_EDeviceActivityLevel_UserInteraction ? 1 : 0);
        vr::VR_Shutdown();
        return 0;
    }
    if (argc >= 3 && !std::strcmp(argv[1], "--keep-awake")) return raise_only(argv[2]);
    handrec::ignore_sigpipe();      // a killed recorder must not take the panel (and its 3 s fade) with it
    struct sigaction sa {};
    sa.sa_handler = on_signal;
    sigaction(SIGTERM, &sa, nullptr);
    sigaction(SIGINT, &sa, nullptr);
    sigaction(SIGHUP, &sa, nullptr);
    if (argc >= 2 && !std::strcmp(argv[1], "--ghost-demo")) {
        if (argc != 5) {
            std::fprintf(stderr, "usage: handrec-panel --ghost-demo <shapes> <script> <seconds>\n");
            return 2;
        }
        return ghost_demo(argv[2], argv[3], argv[4]);
    }
    if (argc < 4) {
        std::fprintf(stderr, "usage: handrec-panel <width> <height> <icon.png>\n");
        return 2;
    }
    const int W = std::atoi(argv[1]), H = std::atoi(argv[2]);
    // "--no-tab" (4th argument): no dashboard tab and no thumbnail, so SteamVR's own menu has nothing of ours to load or
    // lose. Eye runs and unworn checks use it: they need the card/screen/dot overlays only. Dec 27: the Steam menu
    // pages froze empty three times; "Couldn't retrieve overlay metrics for 'trolli.tools.thumb'" is in Steam's log.
    const bool no_tab = argc >= 5 && !std::strcmp(argv[4], "--no-tab");
    vr::EVRInitError err = vr::VRInitError_None;
    vr::VR_Init(&err, vr::VRApplication_Overlay);
    if (err != vr::VRInitError_None) {
        say("error SteamVR not reachable: %s", vr::VR_GetVRInitErrorAsEnglishDescription(err));
        return 1;
    }
    auto* ov = vr::VROverlay();
    vr::VROverlayHandle_t dash = vr::k_ulOverlayHandleInvalid, thumb = vr::k_ulOverlayHandleInvalid;
    // Two card overlays: a new picture goes into the hidden one, which is shown on top before the old one hides, so
    // the card never blinks out (Dec 15 B2: one overlay reloaded and re-shown every second looked like flicker).
    vr::VROverlayHandle_t cards[2] = {vr::k_ulOverlayHandleInvalid, vr::k_ulOverlayHandleInvalid};
    vr::VRApplications()->IdentifyApplication(uint32_t(::getpid()), kKey);   // started by the app, not by SteamVR
    vr::EVROverlayError oe = no_tab ? vr::VROverlayError_None : ov->CreateDashboardOverlay(kKey, "Trolli Tools", &dash, &thumb);
    if (oe != vr::VROverlayError_None) {
        say("error no dashboard tab: %s (already running?)", ov->GetOverlayErrorNameFromEnum(oe));
        vr::VR_Shutdown();
        return 1;
    }
    if (!no_tab) {
        ov->SetOverlayWidthInMeters(dash, kDashWidthM);
        ov->SetOverlayInputMethod(dash, vr::VROverlayInputMethod_Mouse);
        vr::HmdVector2_t scale{{float(W), float(H)}};
        ov->SetOverlayMouseScale(dash, &scale);
        ov->SetOverlayFromFile(thumb, argv[3]);
    }
    // The tab blinked for ~0.5 s on every click while SetOverlayFromFile reloaded it (Trolli, Dec 16). A "cover"
    // overlay stands exactly on the tab: the new picture goes there first and is shown, the tab reloads under it,
    // then the cover hides. Same idea as the two card overlays.
    vr::VROverlayHandle_t cover = vr::k_ulOverlayHandleInvalid;
    if (!no_tab && ov->CreateOverlay("trolli.tools.cover", "Trolli Tools", &cover) == vr::VROverlayError_None) {
        ov->SetOverlayWidthInMeters(cover, kDashWidthM);
        ov->SetOverlaySortOrder(cover, 20);
    }
    int cover_said = 0;
    std::string dash_pending, kb_person, kb_cur;
    int dash_load_in = -1, cover_hide_in = -1;
    // Keys carry our process id: a card left by another copy of the helper can never block ours, and we can tell.
    {
        vr::VROverlayHandle_t old = vr::k_ulOverlayHandleInvalid;
        for (const char* k : {"trolli.tools.card", "trolli.tools.card2"})
            if (ov->FindOverlay(k, &old) == vr::VROverlayError_None) say("error old card overlay %s still shown by another program", k);
    }
    for (int i = 0; i < 2; ++i) {
        char key[64];
        std::snprintf(key, sizeof key, "trolli.tools.card.%d.%d", int(::getpid()), i);
        oe = ov->CreateOverlay(key, "Trolli Tools card", &cards[i]);
        if (oe == vr::VROverlayError_None) {
            ov->SetOverlayWidthInMeters(cards[i], kCardWidthM);
            ov->SetOverlaySortOrder(cards[i], 10);
            ov->SetOverlayAlpha(cards[i], kCardAlpha);
        } else {
            say("error no card overlay: %s", ov->GetOverlayErrorNameFromEnum(oe));
            cards[i] = vr::k_ulOverlayHandleInvalid;
        }
    }
    const bool have_card = cards[0] != vr::k_ulOverlayHandleInvalid && cards[1] != vr::k_ulOverlayHandleInvalid;
    // The camera window (live hand check, Trolli Dec 18): its own overlay right above or below the card.
    vr::VROverlayHandle_t cams = vr::k_ulOverlayHandleInvalid;
    {
        char key[64];
        std::snprintf(key, sizeof key, "trolli.tools.cams.%d", int(::getpid()));
        if (ov->CreateOverlay(key, "Trolli Tools cameras", &cams) == vr::VROverlayError_None) {
            ov->SetOverlayWidthInMeters(cams, kCardWidthM);
            ov->SetOverlaySortOrder(cams, 9);
            ov->SetOverlayAlpha(cams, kCardAlpha);          // the same card look (STYLE.md, Dec 19)
        } else {
            cams = vr::k_ulOverlayHandleInvalid;
        }
    }
    glt::Gl gl;
    const bool use_gl = !std::getenv("HANDREC_NO_GL") && gl.start();
    // The screen overlay: in front of the eyes, fixed to the head, wide enough to fill the view with margin.
    vr::VROverlayHandle_t screen = vr::k_ulOverlayHandleInvalid;
    std::string screen_why;
    if (!use_gl) {
        screen_why = "needs GL";
    } else {
        char key[64];
        std::snprintf(key, sizeof key, "trolli.tools.screen.%d", int(::getpid()));
        const vr::EVROverlayError se = ov->CreateOverlay(key, "Trolli Tools screen", &screen);
        if (se != vr::VROverlayError_None) {
            screen_why = ov->GetOverlayErrorNameFromEnum(se);
            screen = vr::k_ulOverlayHandleInvalid;
        } else {
            static unsigned char white[4 * 4 * 4];
            std::memset(white, 255, sizeof white);
            const glt::GLuint st = gl.texture();
            gl.upload(st, 4, 4, white);
            vr::Texture_t t{reinterpret_cast<void*>(uintptr_t(st)), vr::TextureType_OpenGL, vr::ColorSpace_Auto};
            ov->SetOverlayTexture(screen, &t);
            ov->SetOverlayWidthInMeters(screen, handrec::kScreenWidthM);   // about 152 degrees across, as before
            ov->SetOverlaySortOrder(screen, handrec::kScreenOrder);  // over the hand card and the tab; under the eye card
            ov->SetOverlayInputMethod(screen, vr::VROverlayInputMethod_None);
            vr::HmdMatrix34_t at{};
            at.m[0][0] = at.m[1][1] = at.m[2][2] = 1.f;
            at.m[2][3] = -handrec::kScreenDistM;                 // behind the eye card and every dot (Dec 27)
            ov->SetOverlayTransformTrackedDeviceRelative(screen, vr::k_unTrackedDeviceIndex_Hmd, &at);
            ov->SetOverlayColor(screen, 0.f, 0.f, 0.f);
            ov->SetOverlayAlpha(screen, 0.f);
        }
    }
    // The gaze dot: its own overlay, same GL texture path as the cards; the picture comes once with "dot-file".
    vr::VROverlayHandle_t dot = vr::k_ulOverlayHandleInvalid;
    glt::GLuint dot_tex = 0;
    bool dot_loaded = false;
    if (use_gl) {
        char key[64];
        std::snprintf(key, sizeof key, "trolli.tools.dot.%d", int(::getpid()));
        if (ov->CreateOverlay(key, "Trolli Tools dot", &dot) == vr::VROverlayError_None) {
            ov->SetOverlaySortOrder(dot, handrec::kDotOrder);    // over the eye card (35) and the screen (30)
            ov->SetOverlayInputMethod(dot, vr::VROverlayInputMethod_None);
            dot_tex = gl.texture();
        } else {
            dot = vr::k_ulOverlayHandleInvalid;
        }
    }
    vr::VROverlayHandle_t ecard = vr::k_ulOverlayHandleInvalid;
    glt::GLuint ecard_tex = 0;
    if (use_gl) {
        char key[64];
        std::snprintf(key, sizeof key, "trolli.tools.eyecard.%d", int(::getpid()));
        if (ov->CreateOverlay(key, "Trolli Tools eye card", &ecard) == vr::VROverlayError_None) {
            ov->SetOverlaySortOrder(ecard, handrec::kEyeCardOrder);  // in front of the grey surround (Dec 27)
            ov->SetOverlayInputMethod(ecard, vr::VROverlayInputMethod_None);
            ov->SetOverlayWidthInMeters(ecard, kCardWidthM);
            ov->SetOverlayAlpha(ecard, kCardAlpha);
            ecard_tex = gl.texture();
        } else {
            ecard = vr::k_ulOverlayHandleInvalid;
        }
    }
    handrec::DotState es;       // the eye card's lifetime: the dot's rules, no growing
    handrec::DotState ds;
    constexpr float kDotWidthM = 0.05f;      // 0.05 m at 2 m: about 1.4 degrees
    handrec::ScreenGlide sg;
    auto mono = []() -> double {
        timespec ts{};
        clock_gettime(CLOCK_MONOTONIC, &ts);
        return double(ts.tv_sec) + double(ts.tv_nsec) * 1e-9;
    };
    auto mono_ns = []() -> long long {
        timespec ts{};
        clock_gettime(CLOCK_MONOTONIC, &ts);
        return (long long)ts.tv_sec * 1000000000LL + ts.tv_nsec;
    };
    auto dot_hide = [&](const char* why) {
        if (dot != vr::k_ulOverlayHandleInvalid) ov->HideOverlay(dot);
        say("dot off %s %lld", why, mono_ns());
    };
    auto ecard_hide = [&](const char* why) {
        if (ecard != vr::k_ulOverlayHandleInvalid) ov->HideOverlay(ecard);
        say("eyecard off %s %lld", why, mono_ns());
    };
    // "readback": one line per overlay with what SteamVR reports for it (not what we asked): visible, alpha, grey
    // level, width, sort order, the head-relative distance and offset; err = the first error SteamVR gave, None if none.
    auto readback = [&](const char* name, vr::VROverlayHandle_t h) {
        if (h == vr::k_ulOverlayHandleInvalid) {
            say("readback %s none", name);
            return;
        }
        vr::EVROverlayError err = vr::VROverlayError_None;
        auto keep = [&](vr::EVROverlayError e) {
            if (err == vr::VROverlayError_None) err = e;
        };
        float alpha = -1.f, width = -1.f, r = -1.f, g = -1.f, b = -1.f;
        uint32_t sort = 0;
        vr::TrackedDeviceIndex_t dev = vr::k_unTrackedDeviceIndexInvalid;
        vr::HmdMatrix34_t m{};
        keep(ov->GetOverlayAlpha(h, &alpha));
        keep(ov->GetOverlayWidthInMeters(h, &width));
        keep(ov->GetOverlaySortOrder(h, &sort));
        keep(ov->GetOverlayColor(h, &r, &g, &b));
        const vr::EVROverlayError et = ov->GetOverlayTransformTrackedDeviceRelative(h, &dev, &m);
        keep(et);
        const float x = m.m[0][3], y = m.m[1][3], z = m.m[2][3];
        say("readback %s visible=%d alpha=%.3f level=%.3f width=%.3f sort=%u device=%d dist=%.3f x=%.3f y=%.3f "
            "z=%.3f err=%s", name, ov->IsOverlayVisible(h) ? 1 : 0, alpha, g, width, sort,
            et == vr::VROverlayError_None ? int(dev) : -1, std::sqrt(x * x + y * y + z * z), x, y, z,
            err == vr::VROverlayError_None ? "None" : ov->GetOverlayErrorNameFromEnum(err));
    };
    auto screen_hide = [&](const char* why) {
        if (screen != vr::k_ulOverlayHandleInvalid) {
            ov->SetOverlayAlpha(screen, 0.f);
            ov->HideOverlay(screen);
        }
        say("screen off %s %lld", why, mono_ns());
    };
    glt::GLuint dash_tex[2] = {0, 0}, card_tex[2] = {0, 0}, cams_tex[2] = {0, 0};
    int dash_k = 0, card_k = 0, cams_k = 0;
    if (use_gl) {
        for (int i = 0; i < 2; ++i) dash_tex[i] = gl.texture(), card_tex[i] = gl.texture(), cams_tex[i] = gl.texture();
    }
    // GL textures start at the bottom row; the app's pictures start at the top: the rows are turned over before the
    // upload (handrec::flip_rows) and the bounds stay normal (HANDREC_GL_FLIP=0 turns that off if a picture shows
    // upside down). Dec 20: flipped texture bounds once showed the tab upside down on its first open.
    const bool flip = !(std::getenv("HANDREC_GL_FLIP") && std::string(std::getenv("HANDREC_GL_FLIP")) == "0");
    // Click override for the headset if SteamVR maps mouse y differently: HANDREC_CLICK_FROM_TOP=1/0
    const char* cft = std::getenv("HANDREC_CLICK_FROM_TOP");
    std::vector<unsigned char> px;
    auto gl_show = [&](vr::VROverlayHandle_t h, glt::GLuint* tex, int& k, const std::string& path) -> bool {
        int w = 0, hh = 0;
        if (!glt::read_rgba(path, w, hh, px)) {
            say("error picture file %s", path.c_str());
            return false;
        }
        k = 1 - k;                                   // alternate textures: never rewrite the one SteamVR shows
        if (flip) handrec::flip_rows(px.data(), w, hh);
        gl.upload(tex[k], w, hh, px.data());
        vr::Texture_t t{reinterpret_cast<void*>(uintptr_t(tex[k])), vr::TextureType_OpenGL, vr::ColorSpace_Auto};
        const vr::VRTextureBounds_t b{0.f, 0.f, 1.f, 1.f};      // normal bounds, every time (no state to go stale)
        ov->SetOverlayTextureBounds(h, &b);
        const vr::EVROverlayError e = ov->SetOverlayTexture(h, &t);
        if (e != vr::VROverlayError_None) say("error overlay texture: %s", ov->GetOverlayErrorNameFromEnum(e));
        return e == vr::VROverlayError_None;
    };
    auto dash_file = [&](const char* path) {          // the file path: normal bounds, clicks count from the bottom
        const vr::VRTextureBounds_t b{0.f, 0.f, 1.f, 1.f};
        ov->SetOverlayTextureBounds(dash, &b);
        ov->SetOverlayFromFile(dash, path);
    };
    auto is_raw = [&](const std::string& p) { return use_gl && p.size() > 5 && p.compare(p.size() - 5, 5, ".rgba") == 0; };
    long head_ticks = 0;
    GhostSender ghost_tx;   // after the overlays: its destructor runs first on any return, and hides the hands
    say("ready");
    if (use_gl) say("gl 1");
    else say("gl 0 %s", gl.why.empty() ? "off" : gl.why.c_str());
    {
        vr::ETrackedPropertyError pe = vr::TrackedProp_Success;
        const float ipd = vr::VRSystem()->GetFloatTrackedDeviceProperty(vr::k_unTrackedDeviceIndex_Hmd,
                                                                        vr::Prop_UserIpdMeters_Float, &pe);
        if (pe == vr::TrackedProp_Success) say("ipd %.9f", ipd);   // the full value (Dec 26: it follows the wheel)
    }
    say("worn %d", vr::VRSystem()->GetTrackedDeviceActivityLevel(vr::k_unTrackedDeviceIndex_Hmd) ==
                           vr::k_EDeviceActivityLevel_UserInteraction ? 1 : 0);

    if (restore_awake()) say("keepawake restored");   // a run that crashed left the timeout raised
    std::string buf, line;
    bool card_wanted = false, card_new = false, recenter = false, dash_was = false, quit = false, awake_on = false;
    int activity_was = -1, card_report_was = -1, ticks = 0, front = 0, hide_old_in = -1;
    std::string card_file, cams_file;
    bool cams_new = false, card_at_ok = false;
    float cams_off = 0.f, cams_side = 0.f, card_at[3][4] = {};
    float head_was[3] = {0.f, 0.f, 0.f}, look_was[3] = {0.f, 0.f, -1.f};
    bool have_head = false;
    handrec::CardPlacer placer;
    placer.dist = kCardDistM;
    placer.up = kCardUpM;
    while (!quit && !g_stop) {
        bool have = false;
        for (;;) {
            if (!read_lines(buf, line, have)) {  // the app closed our stdin: it is gone
                quit = true;
                break;
            }
            if (!have) break;
            const handrec::Command c = handrec::parse(line);
            if (no_tab && c.verb == "menu") {
                // no tab to draw on
            } else if (c.verb == "menu" && is_raw(c.arg)) {
                gl_show(dash, dash_tex, dash_k, c.arg);      // in place: the tab never blinks
            } else if (c.verb == "menu" && !c.arg.empty()) {
                // The SDK has no overlay-relative placement any more: copy the tab's own pose, if SteamVR gives it.
                vr::ETrackingUniverseOrigin org = vr::TrackingUniverseStanding;
                vr::HmdMatrix34_t dm{};
                bool can = cover != vr::k_ulOverlayHandleInvalid && ov->IsDashboardVisible();
                if (can) {
                    const vr::EVROverlayError ge = ov->GetOverlayTransformAbsolute(dash, &org, &dm);
                    can = ge == vr::VROverlayError_None && (dm.m[0][0] != 0.f || dm.m[0][2] != 0.f);
                    if (cover_said != (can ? 1 : 2)) {
                        say("cover %s", can ? "on" : ov->GetOverlayErrorNameFromEnum(ge));   // the unworn check reads it
                        cover_said = can ? 1 : 2;
                    }
                    if (can) {
                        for (int k = 0; k < 3; ++k) dm.m[k][3] += dm.m[k][2] * 0.002f;   // 2 mm in front of the tab
                        can = ov->SetOverlayTransformAbsolute(cover, org, &dm) == vr::VROverlayError_None;
                    }
                }
                if (can) {
                    ov->SetOverlayFromFile(cover, c.arg.c_str());
                    ov->ShowOverlay(cover);
                    dash_pending = c.arg;
                    dash_load_in = 3;                           // ~90 ms: the cover is up before the tab reloads
                    cover_hide_in = -1;
                } else {
                    dash_file(c.arg.c_str());
                }
            } else if (c.verb == "card" && !c.arg.empty() && have_card) {
                if (c.arg != card_file) card_new = true;     // the same picture again: nothing to do
                card_file = c.arg;
                card_wanted = true;
            } else if (c.verb == "cams" && !c.arg.empty() && cams != vr::k_ulOverlayHandleInvalid) {
                // "cams <picture> <metres above the card's centre, - = below> [metres right of it, - = left]"
                const size_t sp = c.arg.rfind(' ');
                if (sp != std::string::npos) {
                    cams_file = c.arg.substr(0, sp);
                    cams_off = std::strtof(c.arg.c_str() + sp + 1, nullptr);
                    cams_side = 0.f;
                    const size_t sp0 = cams_file.rfind(' ');      // two numbers: up, then right (Dec 19: side views)
                    if (sp0 != std::string::npos) {
                        char* end = nullptr;
                        const char* num = cams_file.c_str() + sp0 + 1;
                        const float up = std::strtof(num, &end);
                        if (end && end != num && *end == '\0') {
                            cams_side = cams_off;
                            cams_off = up;
                            cams_file.resize(sp0);
                        }
                    }
                    cams_new = true;
                }
            } else if (c.verb == "cams-hide" && cams != vr::k_ulOverlayHandleInvalid) {
                cams_file.clear();
                cams_new = false;
                ov->HideOverlay(cams);
            } else if (c.verb == "card-hide" && have_card) {
                card_wanted = card_new = false;
                card_file.clear();
                placer.placed = false;                       // the next card starts in front of the head again
                for (auto h : cards) ov->HideOverlay(h);
                if (cams != vr::k_ulOverlayHandleInvalid) ov->HideOverlay(cams);
                cams_file.clear();
                card_at_ok = false;
            } else if (c.verb == "keyboard" && !c.arg.empty()) {
                // "keyboard <pN|room> [current name]": SteamVR's keyboard for a person's or room's name; answer
                // "name <pN|room> <text>".
                const size_t sp = c.arg.find(' ');
                kb_person = c.arg.substr(0, sp);
                const std::string cur = sp == std::string::npos ? "" : c.arg.substr(sp + 1);
                kb_cur = cur;
                const vr::EVROverlayError ke = ov->ShowKeyboardForOverlay(
                    dash, vr::k_EGamepadTextInputModeNormal, vr::k_EGamepadTextInputLineModeSingleLine,
                    vr::KeyboardFlag_Modal, (kb_person == "room" || kb_person == "rename") ? "Name of this room" : "Name for this person", 20, cur.c_str(), 0);
                if (ke != vr::VROverlayError_None) say("error keyboard: %s", ov->GetOverlayErrorNameFromEnum(ke));
                else say("keyboard shown %s", kb_person.c_str());
            } else if (c.verb == "distance" && !c.arg.empty()) {
                const float d = std::strtof(c.arg.c_str(), nullptr);
                if (d >= 0.8f && d <= 2.5f) {
                    placer.dist = d;
                    placer.gliding = placer.placed;          // glide to the new distance
                }
            } else if (c.verb == "place") {
                recenter = true;                             // a new take: glide back in front if looked away
            } else if (c.verb == "hide-dashboard") {
                // OpenVR 2.x has no public call that closes the dashboard (only ShowDashboard). Logged, so the run
                // shows whether the menu was still open; closing it needs the hand driver's system button.
                say("dashboard %s", ov->IsDashboardVisible() ? "visible" : "hidden");
            } else if (c.verb == "open") {
                ov->ShowDashboard(kKey);
            } else if (c.verb == "keepawake" && c.arg == "on") {
                const auto r = keep_awake();
                awake_on = r.second >= 0;
                if (r.second < 0) say("error keepawake: could not save the old timeout (%s); nothing changed",
                                      orig_path().c_str());
                else say("keepawake %g %g", r.first, r.second);
            } else if (c.verb == "keepawake" && c.arg == "off") {
                const bool ch = restore_awake();
                awake_on = false;
                say("keepawake off %s %g", ch ? "restored" : "unchanged", screens_timeout());
            } else if (c.verb.compare(0, 5, "ghost") == 0) {
                for (const auto& l : ghost_tx.command(line)) say("%s", l.c_str());
            } else if (c.verb == "readback") {      // eyes --look-check (Dec 27): what SteamVR itself holds
                const std::pair<const char*, vr::VROverlayHandle_t> rb[] = {{"screen", screen}, {"eyecard", ecard},
                                                                             {"dot", dot}};
                for (const auto& r : rb) readback(r.first, r.second);
                say("readback end %lld", mono_ns());
            } else if (c.verb == "screen-renew") {
                if (!sg.renew(mono())) say("error screen-renew not-shown");
            } else if (c.verb == "alive" || c.verb == "screen-alive") {
                sg.ping(mono());
                ds.ping(mono());
                es.ping(mono());
            } else if (c.verb == "eyecard" || c.verb == "eyecard-hide") {
                if (ecard == vr::k_ulOverlayHandleInvalid) {
                    say("error eyecard %s", use_gl ? "no overlay" : "needs GL");
                } else if (c.verb == "eyecard-hide") {
                    if (es.shown) {
                        es.hide();
                        ecard_hide("done");
                    }
                } else {
                    char file[1024] = {0};
                    float yaw = 0.f, pitch = 0.f, dist = 0.f, dx = 0.f, dy = 0.f;
                    int w = 0, hh = 0;
                    if (std::sscanf(c.arg.c_str(), "%1023s %f %f %f %f %f", file, &yaw, &pitch, &dist, &dx, &dy) != 6 ||
                        !handrec::shown_dist_ok(dist) || std::fabs(yaw) > 60.f || std::fabs(pitch) > 60.f ||
                        std::fabs(dx) > 1.f || std::fabs(dy) > 1.f) {
                        say("error eyecard wants <picture> <yaw> <pitch> <metres> <dx> <dy>");
                    } else if (!glt::read_rgba(file, w, hh, px)) {
                        say("error eyecard picture %s", file);
                    } else {
                        if (flip) handrec::flip_rows(px.data(), w, hh);
                        gl.upload(ecard_tex, w, hh, px.data());
                        vr::Texture_t t{reinterpret_cast<void*>(uintptr_t(ecard_tex)), vr::TextureType_OpenGL, vr::ColorSpace_Auto};
                        vr::HmdMatrix34_t at{};
                        handrec::eyecard_transform(yaw, pitch, dist, dx, dy, at.m);
                        const bool was = es.shown;
                        es.show(kCardWidthM, 0.0, mono());
                        vr::EVROverlayError e = ov->SetOverlayTexture(ecard, &t);
                        if (e == vr::VROverlayError_None)
                            e = ov->SetOverlayTransformTrackedDeviceRelative(ecard, vr::k_unTrackedDeviceIndex_Hmd, &at);
                        if (e == vr::VROverlayError_None && !was) e = ov->ShowOverlay(ecard);
                        if (e != vr::VROverlayError_None) {
                            say("error eyecard %s", ov->GetOverlayErrorNameFromEnum(e));
                            es.hide();
                            ecard_hide("error");
                        } else {
                            say("eyecard %.2f %.2f %lld", yaw, pitch, mono_ns());
                        }
                    }
                }
            } else if (c.verb == "dot-file" || c.verb == "dot" || c.verb == "dot-hide") {
                if (dot == vr::k_ulOverlayHandleInvalid) {
                    say("error dot %s", use_gl ? "no overlay" : "needs GL");
                } else if (c.verb == "dot-file") {
                    int w = 0, hh = 0;
                    if (!glt::read_rgba(c.arg, w, hh, px)) {
                        say("error dot picture %s", c.arg.c_str());
                    } else {
                        if (flip) handrec::flip_rows(px.data(), w, hh);
                        gl.upload(dot_tex, w, hh, px.data());
                        vr::Texture_t t{reinterpret_cast<void*>(uintptr_t(dot_tex)), vr::TextureType_OpenGL, vr::ColorSpace_Auto};
                        const vr::EVROverlayError e = ov->SetOverlayTexture(dot, &t);
                        dot_loaded = e == vr::VROverlayError_None;
                        if (dot_loaded) say("dot loaded");
                        else say("error dot %s", ov->GetOverlayErrorNameFromEnum(e));
                    }
                } else if (c.verb == "dot-hide") {
                    if (ds.shown) {
                        ds.hide();
                        dot_hide("done");
                    }
                } else {
                    float yaw = 0.f, pitch = 0.f, dist = 0.f;
                    double grow = 0.0;
                    if (!dot_loaded) {
                        say("error dot no picture");
                    } else if (std::sscanf(c.arg.c_str(), "%f %f %f %lf", &yaw, &pitch, &dist, &grow) != 4 ||
                               !handrec::shown_dist_ok(dist) || std::fabs(yaw) > 60.f || std::fabs(pitch) > 60.f) {
                        say("error dot wants <yaw> <pitch> <metres> <grow s>");
                    } else {
                        vr::HmdMatrix34_t at{};
                        handrec::dot_transform(yaw, pitch, dist, at.m);
                        ds.show(kDotWidthM, grow, mono());
                        ov->SetOverlayWidthInMeters(dot, ds.width);
                        const vr::EVROverlayError e1 =
                            ov->SetOverlayTransformTrackedDeviceRelative(dot, vr::k_unTrackedDeviceIndex_Hmd, &at);
                        const vr::EVROverlayError e2 = e1 == vr::VROverlayError_None ? ov->ShowOverlay(dot) : e1;
                        if (e2 != vr::VROverlayError_None) {
                            say("error dot %s", ov->GetOverlayErrorNameFromEnum(e2));
                            ds.hide();
                            dot_hide("error");
                        } else {
                            say("dot %.2f %.2f %lld", yaw, pitch, mono_ns());
                        }
                    }
                }
            } else if (c.verb == "screen" || c.verb == "screen-off" || c.verb == "screen-quick") {
                if (screen == vr::k_ulOverlayHandleInvalid) {
                    say("error screen %s", screen_why.c_str());
                } else if (c.verb == "screen-quick") {
                    float lv = 0.f;
                    if (std::sscanf(c.arg.c_str(), "%f", &lv) != 1) {
                        say("error screen-quick wants <level 0..1>");
                    } else {
                        const handrec::ScreenGlide::Quick q = sg.quick(lv, mono());
                        if (q == handrec::ScreenGlide::QuickGap) say("error screen-quick refused gap");
                        else if (q == handrec::ScreenGlide::QuickCount) say("error screen-quick refused count");
                        else if (q == handrec::ScreenGlide::QuickNotShown) say("error screen-quick refused not-shown");
                    }
                } else if (c.verb == "screen-off") {
                    sg.off(std::atof(c.arg.c_str()), mono());
                } else {
                    float lv = 0.f;
                    double secs = 0.0;
                    if (std::sscanf(c.arg.c_str(), "%f %lf", &lv, &secs) != 2) {
                        say("error screen wants <level 0..1> <seconds>");
                    } else {
                        const bool was = sg.shown;
                        sg.screen(lv, secs, mono());
                        if (!was) {
                            ov->SetOverlayAlpha(screen, 0.f);
                            ov->SetOverlayColor(screen, sg.level, sg.level, sg.level);
                            const vr::EVROverlayError e = ov->ShowOverlay(screen);
                            if (e != vr::VROverlayError_None) {
                                say("error screen %s", ov->GetOverlayErrorNameFromEnum(e));
                                sg.drop();
                            }
                        }
                    }
                }
            } else if (c.verb == "quit") {
                quit = true;
            }
        }
        if (dot != vr::k_ulOverlayHandleInvalid) {
            const handrec::DotState::Step dst = ds.step(mono());
            if (dst == handrec::DotState::Grow) ov->SetOverlayWidthInMeters(dot, ds.width);
            else if (dst == handrec::DotState::HideAlive) dot_hide("alive-timeout");
            else if (dst == handrec::DotState::HideLimit) dot_hide("limit");
        }
        if (ecard != vr::k_ulOverlayHandleInvalid) {
            const handrec::DotState::Step est = es.step(mono());
            if (est == handrec::DotState::HideAlive) ecard_hide("alive-timeout");
            else if (est == handrec::DotState::HideLimit) ecard_hide("limit");
        }
        if (screen != vr::k_ulOverlayHandleInvalid) {
            const handrec::ScreenGlide::Step st = sg.step(mono());
            if (st == handrec::ScreenGlide::Changed) {
                const vr::EVROverlayError e1 = ov->SetOverlayColor(screen, sg.level, sg.level, sg.level);
                const vr::EVROverlayError e2 = ov->SetOverlayAlpha(screen, sg.alpha);
                if (e1 != vr::VROverlayError_None || e2 != vr::VROverlayError_None) {
                    say("error screen %s", ov->GetOverlayErrorNameFromEnum(e1 != vr::VROverlayError_None ? e1 : e2));
                    sg.drop();
                    screen_hide("error");
                } else {
                    say("screen %.3f %.3f %lld", sg.level, sg.alpha, mono_ns());
                }
            } else if (st == handrec::ScreenGlide::Hide) {
                screen_hide("done");
            } else if (st == handrec::ScreenGlide::FadeAlive) {
                say("screen fading alive-timeout %lld", mono_ns());     // the recorder is gone: 3 s to the scene
            } else if (st == handrec::ScreenGlide::HideAlive) {
                screen_hide("alive-timeout");
            } else if (st == handrec::ScreenGlide::HideLimit) {
                screen_hide("limit");
            }
        }

        const bool dash_now = ov->IsDashboardVisible();
        if (dash_load_in >= 0 && dash_load_in-- == 0) {
            dash_file(dash_pending.c_str());
            cover_hide_in = 12;                                 // ~360 ms for the tab's own reload
        }
        if (cover_hide_in >= 0 && cover_hide_in-- == 0) ov->HideOverlay(cover);
        if (!dash_now && cover != vr::k_ulOverlayHandleInvalid && ov->IsOverlayVisible(cover)) {
            if (dash_load_in >= 0) dash_file(dash_pending.c_str());
            dash_load_in = cover_hide_in = -1;
            ov->HideOverlay(cover);                             // never float without the dashboard
        }
        if (dash_now != dash_was) {
            say("dashboard %d", dash_now ? 1 : 0);
            dash_was = dash_now;
        }
        if (have_card) {
            // While the dashboard is open it shows the same card; the floating one would only stand in front of it.
            if (card_wanted && !dash_now) {
                vr::TrackedDevicePose_t pose{};
                vr::VRSystem()->GetDeviceToAbsoluteTrackingPose(vr::TrackingUniverseStanding, 0.f, &pose, 1);
                if (pose.bPoseIsValid) {
                    const auto& hm = pose.mDeviceToAbsoluteTracking.m;
                    if (recenter) placer.recenter(hm);
                    recenter = false;
                    float m[3][4];
                    if (placer.step(hm, m)) {
                        vr::HmdMatrix34_t t{};
                        std::memcpy(t.m, m, sizeof m);
                        for (auto h : cards) ov->SetOverlayTransformAbsolute(h, vr::TrackingUniverseStanding, &t);
                        std::memcpy(card_at, m, sizeof m);
                        card_at_ok = true;
                        cams_new = cams_new || !cams_file.empty();        // moves with the card
                    }
                }
                if (placer.placed && card_new && is_raw(card_file)) {
                    // One overlay, its texture replaced in place: no swap, no blink, no stacked cards.
                    if (gl_show(cards[front], card_tex, card_k, card_file) && !ov->IsOverlayVisible(cards[front]))
                        ov->ShowOverlay(cards[front]);
                    card_new = false;
                } else if (placer.placed && card_new) {
                    const int back = 1 - front;
                    const bool any = ov->IsOverlayVisible(cards[front]);
                    const vr::EVROverlayError fe = ov->SetOverlayFromFile(cards[back], card_file.c_str());
                    if (fe != vr::VROverlayError_None) {
                        say("error card picture: %s", ov->GetOverlayErrorNameFromEnum(fe));
                    } else {
                        ov->SetOverlaySortOrder(cards[back], 11);   // on top of the old one until it hides
                        ov->SetOverlaySortOrder(cards[front], 10);
                        ov->ShowOverlay(cards[back]);
                        if (any) hide_old_in = 0;                   // this tick: two see-through cards never stack (B4)
                        front = back;
                    }
                    card_new = false;
                }
                if (placer.placed && !ov->IsOverlayVisible(cards[front]) && !card_file.empty())
                    ov->ShowOverlay(cards[front]);                  // e.g. back from the dashboard
                if (hide_old_in >= 0 && hide_old_in-- == 0) ov->HideOverlay(cards[1 - front]);
                if (cams != vr::k_ulOverlayHandleInvalid && cams_new && card_at_ok && placer.placed) {
                    vr::HmdMatrix34_t t{};
                    std::memcpy(t.m, card_at, sizeof card_at);
                    for (int k = 0; k < 3; ++k)                                        // along the card's up and right
                        t.m[k][3] += card_at[k][1] * cams_off + card_at[k][0] * cams_side;
                    ov->SetOverlayTransformAbsolute(cams, vr::TrackingUniverseStanding, &t);
                    const bool ok = is_raw(cams_file) ? gl_show(cams, cams_tex, cams_k, cams_file)
                                                      : ov->SetOverlayFromFile(cams, cams_file.c_str()) == vr::VROverlayError_None;
                    if (ok && !ov->IsOverlayVisible(cams)) ov->ShowOverlay(cams);
                    cams_new = false;
                }
            } else {
                if (cams != vr::k_ulOverlayHandleInvalid && ov->IsOverlayVisible(cams)) {
                    ov->HideOverlay(cams);
                    if (!cams_file.empty()) cams_new = true;          // shown again with the card
                }
                for (auto h : cards)
                    if (ov->IsOverlayVisible(h)) ov->HideOverlay(h);
                hide_old_in = -1;
                if (!card_file.empty()) card_new = true;           // shown again later: load the latest picture
            }
            // "card <shown> <degrees from the gaze>": once a second while it should show (the dry run checks it).
            if (card_wanted && ++ticks % 33 == 0) {
                vr::TrackedDevicePose_t pose{};
                vr::VRSystem()->GetDeviceToAbsoluteTrackingPose(vr::TrackingUniverseStanding, 0.f, &pose, 1);
                const int shown = ov->IsOverlayVisible(cards[front]) ? 1 : 0;
                const int deg = pose.bPoseIsValid && placer.placed
                                    ? int(handrec::view_angle(pose.mDeviceToAbsoluteTracking.m, placer.pos)) : -1;
                const int report = shown * 1000 + (deg < 0 ? 999 : deg / 10);
                if (report != card_report_was || ticks % 330 == 0) say("card %d %d", shown, deg);
                card_report_was = report;
            }
        }
        vr::VREvent_t ev{};
        while (!no_tab && ov->PollNextOverlayEvent(dash, &ev, sizeof ev)) {
            // Done, Enter, or the "Search" key the keyboard showed the first time (Trolli, Dec 16: the name was
            // lost) all save the name. Closing it keeps what was typed too, unless nothing changed.
            const bool enter = ev.eventType == vr::VREvent_KeyboardCharInput &&
                               (ev.data.keyboard.cNewInput[0] == '\n' || ev.data.keyboard.cNewInput[0] == '\r');
            if ((ev.eventType == vr::VREvent_KeyboardDone || enter ||
                 ev.eventType == vr::VREvent_KeyboardClosed) && !kb_person.empty()) {
                char text[64] = {0};
                ov->GetKeyboardText(text, sizeof text);
                std::string t = handrec::utf8_trim(std::string(text));
                for (char& q : t)
                    if (q == '\n' || q == '\r') q = ' ';
                while (!t.empty() && t.back() == ' ') t.pop_back();
                const char* how = ev.eventType == vr::VREvent_KeyboardDone ? "done" : enter ? "enter" : "closed";
                if (ev.eventType == vr::VREvent_KeyboardClosed && t == kb_cur) {
                    say("keyboard closed %s", kb_person.c_str());    // nothing typed: nothing to save
                } else {
                    say("name %s %s", kb_person.c_str(), t.c_str());
                    say("keyboard %s %s", how, kb_person.c_str());
                }
                if (enter) ov->HideKeyboard();
                kb_person.clear();
            }
            if (ev.eventType == vr::VREvent_MouseButtonDown && ev.data.mouse.button == vr::VRMouseButton_Left)
                say("click %d %d", int(ev.data.mouse.x + 0.5f),
                    handrec::click_y(ev.data.mouse.y, H, cft ? std::string(cft) == "1" : false));   // bounds always 0..1
        }
        vr::VREvent_t sys{};
        while (vr::VRSystem() && vr::VRSystem()->PollNextEvent(&sys, sizeof sys)) {
            if (sys.trackedDeviceIndex == vr::k_unTrackedDeviceIndex_Hmd &&
                (sys.eventType == vr::VREvent_TrackedDeviceUserInteractionStarted ||
                 sys.eventType == vr::VREvent_TrackedDeviceUserInteractionEnded))
                say("worn %d", sys.eventType == vr::VREvent_TrackedDeviceUserInteractionStarted ? 1 : 0);
            if (sys.eventType == vr::VREvent_IpdChanged) say("ipd %.9f", sys.data.ipd.ipdMeters);   // turned wheel
            if (sys.eventType == vr::VREvent_EnterStandbyMode) say("standby 1");
            if (sys.eventType == vr::VREvent_LeaveStandbyMode) say("standby 0");
            if (sys.eventType == vr::VREvent_Quit) {
                vr::VRSystem()->AcknowledgeQuit_Exiting();
                quit = true;
            }
        }
        // "moving": the head moved (over 3 degrees or 3 cm in a second). A second presence signal: SteamVR's "worn"
        // dropped for over a minute while Trolli wore the headset (Dec 15 run B); a headset on a desk does not move.
        if (ticks % 33 == 0) {
            vr::TrackedDevicePose_t hp{};
            vr::VRSystem()->GetDeviceToAbsoluteTrackingPose(vr::TrackingUniverseStanding, 0.f, &hp, 1);
            if (hp.bPoseIsValid) {
                const auto& hm = hp.mDeviceToAbsoluteTracking.m;
                float d2 = 0.f;
                for (int k = 0; k < 3; ++k) d2 += (hm[k][3] - head_was[k]) * (hm[k][3] - head_was[k]);
                const float pt[3] = {head_was[0] + look_was[0], head_was[1] + look_was[1], head_was[2] + look_was[2]};
                const bool moved = have_head && (d2 > 0.0009f || handrec::view_angle(hm, pt) > 3.f);
                if (moved) say("moving");
                for (int k = 0; k < 3; ++k) head_was[k] = hm[k][3], look_was[k] = -hm[k][2];
                have_head = true;
            }
        }
        if (ghost_tx.on()) feed_head(ghost_tx);
        if (++head_ticks % 10 == 0) {      // ~3 Hz: the app moves the camera window's dots with the head (Dec 19)
            double hy, hp;
            ghost::Vec3 hpos;
            if (ghost_tx.head_rel(hy, hp, hpos))
                say("head %.4f %.4f %.3f %.3f %.3f", hy, hp, hpos.x, hpos.y, hpos.z);
        }
        if (!card_wanted) ++ticks;
        const int act = int(vr::VRSystem()->GetTrackedDeviceActivityLevel(vr::k_unTrackedDeviceIndex_Hmd));
        if (act != activity_was) {
            say("activity %d", act);
            activity_was = act;
        }
        sleep_ms(30);
    }
    if (ds.shown) {                  // quit, stdin EOF or a signal: the dot and the screen go at once, first
        ds.hide();
        dot_hide(g_stop ? "signal" : "quit");
    }
    if (es.shown) {
        es.hide();
        ecard_hide(g_stop ? "signal" : "quit");
    }
    if (sg.shown) {                  // the grey fades to the scene over 3 s, never a hard cut to a bright room
        const char* why = g_stop ? "signal" : "quit";
        if (screen != vr::k_ulOverlayHandleInvalid && !vr_quit_requested()) {
            sg.end_fade(mono());
            say("screen fading %s %lld", why, mono_ns());
            const double t_end = mono() + handrec::ScreenGlide::kFullS + 1.0;
            while (sg.shown && mono() < t_end) {
                if (sg.step(mono()) == handrec::ScreenGlide::Changed) {
                    if (ov->SetOverlayAlpha(screen, sg.alpha) != vr::VROverlayError_None) break;
                }
                sleep_ms(30);
            }
        }
        sg.drop();
        screen_hide(why);
    }
    ghost_tx.command("ghost off");   // quit, stdin EOF or a signal: the hands go first, the viewer need not wait 300 ms
    ghost_tx.stop();
    if (awake_on || access(orig_path().c_str(), F_OK) == 0) restore_awake();
    if (g_stop) say("stopped by signal");
    // Gentle teardown, as gazedot does it.
    if (have_card) {
        for (auto h : cards) ov->HideOverlay(h);
        sleep_ms(100);
        for (auto h : cards) ov->DestroyOverlay(h);
    }
    if (cams != vr::k_ulOverlayHandleInvalid) {
        ov->HideOverlay(cams);
        ov->DestroyOverlay(cams);
    }
    if (screen != vr::k_ulOverlayHandleInvalid) {
        ov->HideOverlay(screen);
        ov->DestroyOverlay(screen);
    }
    if (dot != vr::k_ulOverlayHandleInvalid) {
        ov->HideOverlay(dot);
        ov->DestroyOverlay(dot);
    }
    if (ecard != vr::k_ulOverlayHandleInvalid) {
        ov->HideOverlay(ecard);
        ov->DestroyOverlay(ecard);
    }
    if (cover != vr::k_ulOverlayHandleInvalid) {
        ov->HideOverlay(cover);
        ov->DestroyOverlay(cover);
    }
    if (!no_tab) {
        ov->HideOverlay(dash);
        sleep_ms(150);
        ov->DestroyOverlay(dash);
        ov->DestroyOverlay(thumb);
        sleep_ms(150);
    }
    vr::VR_Shutdown();
    say("bye");
    return 0;
}
