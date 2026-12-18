// touchcal: a short, RECORD-ONLY calibration run for hand touch. It shows one panel in front of you with 7 dots,
// lights them one after another, and records where the tracked index fingertips are relative to the lit dot.
// It never writes /dev/shm/fht-touch-planes, injects no input, and uses no SetOverlayRaw: the pictures are
// absolute-path PNGs (atomic write) loaded with SetOverlayFromFile.
//
//   touchcal [--duration S] [--out FILE.csv]        (see README.md)
//
// Exit codes: 0 done / interrupted, 1 bad usage or file error, 2 no SteamVR (no retry), 3 other OpenVR failure.
//
// Safety: it exits by itself after at most 60 s (--duration, default 45; the run itself takes 40 s), on SIGINT/SIGTERM
// and on VREvent_Quit. Teardown is gentle: hide, sleep 100 ms, destroy, VR_Shutdown.
//
// IVR calls (all counted in IpcBudget, limit 90/s, optional calls are skipped when it is used up):
//   steady state: PollNextEvent 10/s (+1 per event, at most 4 events per poll), GetRawZeroPose... 1/s,
//                 SetOverlayFromFile once per dot change (every 5 s)  ->  about 11 per second, 15 in a change second.
//   start-up second: GetDeviceToAbsoluteTrackingPose (<= 10 tries/s), CreateOverlay + width + input method +
//                 from-file + transform + show = 6 -> well under 40.
// Tips are read from /dev/shm/fht-touch-tips (a memory map, no IVR call) at 60 Hz.
#include <openvr.h>

#include "touchcal_geom.h"
#include "touch_shm.h"

#include <signal.h>
#include <sys/stat.h>
#include <unistd.h>

#include <algorithm>
#include <chrono>
#include <cmath>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <ctime>
#include <string>
#include <thread>
#include <vector>

namespace {

namespace tc = touchcal;
using tc::Mat34;
using tc::Panel;
using touch::Vec3;

volatile sig_atomic_t g_stop = 0;
void on_signal(int) { g_stop = 1; }

touch::geom::IpcBudget g_ipc(90);  // every IVROverlay / IVRSystem call is counted here

Mat34 to_mat(const vr::HmdMatrix34_t& m) {
    Mat34 r;
    for (int i = 0; i < 3; ++i)
        for (int j = 0; j < 3; ++j) r.r[i][j] = m.m[i][j];
    r.t = {m.m[0][3], m.m[1][3], m.m[2][3]};
    return r;
}
vr::HmdMatrix34_t panel_matrix(const Panel& p) {  // overlay axes: x right, y up, z = normal (toward the viewer)
    vr::HmdMatrix34_t m{};
    const Vec3 cols[3] = {p.right, p.up, p.n};
    for (int c = 0; c < 3; ++c) {
        m.m[0][c] = cols[c].x;
        m.m[1][c] = cols[c].y;
        m.m[2][c] = cols[c].z;
    }
    m.m[0][3] = p.c.x;
    m.m[1][3] = p.c.y;
    m.m[2][3] = p.c.z;
    return m;
}

void msleep(int ms) { std::this_thread::sleep_for(std::chrono::milliseconds(ms)); }

// ---------------------------------------------------------------- files
// Writes `data` to `path` atomically (temp file + rename). Returns false on any failure (temp file removed).
bool write_atomic(const std::string& path, const void* data, size_t n) {
    const std::string tmp = path + ".tmp." + std::to_string(getpid());
    FILE* f = std::fopen(tmp.c_str(), "wb");
    if (!f) return false;
    const bool ok = std::fwrite(data, 1, n, f) == n;
    const bool closed = std::fclose(f) == 0;
    if (!ok || !closed || std::rename(tmp.c_str(), path.c_str()) != 0) {
        std::remove(tmp.c_str());
        return false;
    }
    return true;
}

std::string runtime_dir() {
    const char* rt = std::getenv("XDG_RUNTIME_DIR");
    return (rt && rt[0] == '/') ? rt : "/tmp";
}
std::string frame_path(int frame) {
    return runtime_dir() + "/touchcal-" + std::to_string(getpid()) + "-" + std::to_string(frame) + ".png";
}

struct Frames {  // the 9 pictures, written once at start, removed at exit
    std::vector<std::string> paths;
    bool write_all() {
        for (int f = 0; f <= tc::kNumDots + 1; ++f) {
            const auto png = touch::geom::png_encode_rgba(tc::kImgW, tc::kImgH, tc::render_frame(f));
            const std::string p = frame_path(f);
            paths.push_back(p);  // listed first so a failure still cleans up
            if (!write_atomic(p, png.data(), png.size())) return false;
        }
        return true;
    }
    ~Frames() {
        for (const auto& p : paths) std::remove(p.c_str());
    }
};

std::string default_out_path() {
    const char* home = std::getenv("HOME");
    return std::string(home && *home ? home : "/tmp") + "/handtouch/touchcal-" + std::to_string(long(std::time(nullptr))) + ".csv";
}
void make_parent_dir(const std::string& path) {  // one level only, like mkdir (not -p)
    const size_t s = path.rfind('/');
    if (s == std::string::npos || s == 0) return;
    ::mkdir(path.substr(0, s).c_str(), 0755);
}
std::string summary_path(const std::string& csv) {
    const std::string ext = ".csv";
    if (csv.size() > ext.size() && csv.compare(csv.size() - ext.size(), ext.size(), ext) == 0)
        return csv.substr(0, csv.size() - ext.size()) + ".summary.json";
    return csv + ".summary.json";
}

// ---------------------------------------------------------------- csv helpers
void num(std::string& out, double v, const char* fmt = "%.5f") {
    out += ',';
    if (!std::isfinite(v)) return;
    char b[48];
    std::snprintf(b, sizeof b, fmt, v);
    out += b;
}
void vec(std::string& out, Vec3 v, bool ok = true) {
    for (float f : {v.x, v.y, v.z}) num(out, ok ? double(f) : double(NAN));
}
std::string csv_header() {
    std::string h = "t,phase,dot,dot_x,dot_y,dot_z,n_x,n_y,n_z";
    for (const char* hand : {"R", "L"}) {
        const std::string p = std::string(",") + hand + "_";
        for (const char* c : {"flags", "state", "age_ms", "tip_x", "tip_y", "tip_z", "dir_x", "dir_y", "dir_z", "depth", "dx", "dy"})
            h += p + c;
    }
    for (int r = 0; r < 3; ++r)
        for (int c = 0; c < 4; ++c) h += ",r2s_" + std::to_string(r) + std::to_string(c);
    return h;
}

// ---------------------------------------------------------------- summary json
std::string jnum(double v, const char* fmt = "%.6g") {
    if (!std::isfinite(v)) return "null";
    char b[48];
    std::snprintf(b, sizeof b, fmt, v);
    return b;
}
std::string jvec(Vec3 v) { return "[" + jnum(v.x, "%.5f") + "," + jnum(v.y, "%.5f") + "," + jnum(v.z, "%.5f") + "]"; }
std::string jmat(const Mat34& m) {
    std::string s = "[";
    for (int r = 0; r < 3; ++r) {
        s += r ? ",[" : "[";
        s += jnum(m.r[r][0], "%.6f") + "," + jnum(m.r[r][1], "%.6f") + "," + jnum(m.r[r][2], "%.6f") + "," +
             jnum(r == 0 ? m.t.x : r == 1 ? m.t.y : m.t.z, "%.5f") + "]";
    }
    return s + "]";
}
std::string jstats(const tc::HandStats& h) {
    return "{\"n\":" + std::to_string(h.n) + ",\"n_tracked\":" + std::to_string(h.n_tracked) +
           ",\"tracked_frac\":" + jnum(h.tracked_frac, "%.4f") + ",\"depth_median_m\":" + jnum(h.depth_med, "%.5f") +
           ",\"depth_p10_m\":" + jnum(h.depth_p10, "%.5f") + ",\"depth_p90_m\":" + jnum(h.depth_p90, "%.5f") +
           ",\"error_median_mm\":" + jnum(h.err_med_mm, "%.3f") +
           ",\"frac_touch\":" + jnum(h.frac_touch, "%.4f") + ",\"frac_touch_of_all\":" + jnum(h.frac_touch_all, "%.4f") + "}";
}

struct Run {
    std::vector<tc::Sample> win[tc::kNumDots][2];  // [dot][hand: 0 = R, 1 = L], last 3 s of the dot
    long dot_phase_samples = 0, dot_phase_tracked[2] = {0, 0};
};

}  // namespace

int main(int argc, char** argv) {
    double duration = tc::kDefaultDurationS;
    std::string out_path = default_out_path();
    for (int i = 1; i < argc; ++i) {
        const std::string a = argv[i];
        double d;
        if (a == "--duration" && i + 1 < argc) {
            if (!touch::geom::parse_double(argv[++i], d) || d <= 0) { std::fprintf(stderr, "touchcal: bad --duration\n"); return 1; }
            duration = tc::clamp_duration(d);
        } else if (a == "--out" && i + 1 < argc) out_path = argv[++i];
        else {
            std::fprintf(stderr, "usage: touchcal [--duration S (max 60, default 45)] [--out FILE.csv]\n");
            return 1;
        }
    }

    struct sigaction sa {};
    sa.sa_handler = on_signal;  // no SA_RESTART: a signal interrupts sleeps
    sigaction(SIGINT, &sa, nullptr);
    sigaction(SIGTERM, &sa, nullptr);
    signal(SIGPIPE, SIG_IGN);

    // ---- OpenVR: once, no retry.
    vr::EVRInitError err = vr::VRInitError_None;
    vr::IVRSystem* sys = vr::VR_Init(&err, vr::VRApplication_Overlay);
    if (!sys) {
        std::fprintf(stderr, "touchcal: SteamVR is not running or not reachable (VR_Init: %s). Start SteamVR / put the headset on, then run it again.\n",
                     vr::VR_GetVRInitErrorAsEnglishDescription(err));
        return 2;
    }
    const double t_start = touch::now_s(), deadline = t_start + duration;
    auto stop = [&] { return g_stop != 0 || touch::now_s() >= deadline; };
    vr::IVROverlay* ov = vr::VROverlay();
    if (!ov) {
        std::fprintf(stderr, "touchcal: no IVROverlay\n");
        vr::VR_Shutdown();
        return 3;
    }

    // ---- files (after VR is known to be there, so a failed start leaves nothing behind)
    make_parent_dir(out_path);
    FILE* csv = std::fopen(out_path.c_str(), "w");
    if (!csv) {
        std::fprintf(stderr, "touchcal: can't write %s\n", out_path.c_str());
        vr::VR_Shutdown();
        return 1;
    }
    Frames frames;
    if (!frames.write_all()) {
        std::fprintf(stderr, "touchcal: can't write the pictures under %s\n", runtime_dir().c_str());
        std::fclose(csv);
        vr::VR_Shutdown();
        return 1;
    }

    // ---- head pose in Standing (the only thing the panel placement depends on)
    Mat34 head;
    bool have_head = false;
    for (int i = 0; i < 30 && !have_head && !stop(); ++i) {
        g_ipc.tick(touch::now_s());
        vr::TrackedDevicePose_t pose{};
        g_ipc.count();
        sys->GetDeviceToAbsoluteTrackingPose(vr::TrackingUniverseStanding, 0.f, &pose, 1);
        if (pose.bPoseIsValid && pose.bDeviceIsConnected) {
            head = to_mat(pose.mDeviceToAbsoluteTracking);
            have_head = head.finite();
        }
        if (!have_head) msleep(100);
    }
    if (!have_head) {
        std::fprintf(stderr, "touchcal: no valid headset pose%s\n", g_stop ? " (interrupted)" : "");
        std::fclose(csv);
        std::remove(out_path.c_str());
        vr::VR_Shutdown();
        return g_stop ? 0 : 3;
    }
    const Panel panel = tc::place_panel(head);  // fixed in the room (Standing)

    Mat34 r2s = to_mat(sys->GetRawZeroPoseToStandingAbsoluteTrackingPose());
    g_ipc.count();
    const Mat34 r2s_first = r2s;
    if (!r2s.finite()) r2s = Mat34{};
    Panel rp = tc::raw_panel(panel, r2s);

    // ---- the overlay
    vr::VROverlayHandle_t h = 0;
    g_ipc.count();
    const vr::VROverlayError cerr = ov->CreateOverlay("fht.touchcal", "touchcal", &h);
    if (cerr != vr::VROverlayError_None || !h) {
        std::fprintf(stderr, "touchcal: CreateOverlay failed (%s) - is another touchcal running?\n", ov->GetOverlayErrorNameFromEnum(cerr));
        std::fclose(csv);
        std::remove(out_path.c_str());
        vr::VR_Shutdown();
        return 3;
    }
    bool shown = false;
    int exit_code = 0;
    bool interrupted = false, completed = false;
    Run run;
    double max_ipc = 0;
    long rows = 0;
    {
        g_ipc.count(5);
        ov->SetOverlayWidthInMeters(h, panel.w);
        ov->SetOverlayInputMethod(h, vr::VROverlayInputMethod_None);  // never a laser target
        vr::HmdMatrix34_t pm = panel_matrix(panel);
        ov->SetOverlayTransformAbsolute(h, vr::TrackingUniverseStanding, &pm);
        const vr::VROverlayError ferr = ov->SetOverlayFromFile(h, frames.paths[0].c_str());
        if (ferr != vr::VROverlayError_None) {
            std::fprintf(stderr, "touchcal: SetOverlayFromFile failed (%s)\n", ov->GetOverlayErrorNameFromEnum(ferr));
            exit_code = 3;
        } else {
            g_ipc.count();
            ov->ShowOverlay(h);
            shown = true;
        }
    }

    if (exit_code == 0) {
        std::fprintf(stderr, "touchcal: panel up, %.0f s run. Touch the green dot with your RIGHT index fingertip and hold it there until the next one lights.\n", tc::kTotalS);
        std::string hdr = csv_header();
        hdr += '\n';
        std::fputs(hdr.c_str(), csv);

        touch::TipsShm tips_shm(touch::kTipsPath);
        touch::Tips tips{};
        bool have_tips = false;
        int shown_frame = 0;
        const double t0 = touch::now_s();
        double next_events = t0, next_r2s = t0 + 1.0, next_flush = t0 + 1.0;
        auto next_tick = std::chrono::steady_clock::now();
        const auto period = std::chrono::microseconds(16667);  // 60 Hz
        Mat34 last_r2s = r2s;

        while (!stop()) {
            const double now = touch::now_s(), t = now - t0;
            g_ipc.tick(now);
            max_ipc = std::max<double>(max_ipc, std::max(g_ipc.last_second(), g_ipc.used()));
            const tc::Phase ph = tc::phase_at(t);
            if (ph.kind == tc::Kind::Finished) { completed = true; break; }

            // events at 10 Hz (at most 4 per poll; the rest wait for the next poll)
            if (now >= next_events && !g_ipc.exhausted()) {
                next_events = now + 0.1;
                vr::VREvent_t ev;
                for (int n = 0; n < 4; ++n) {
                    g_ipc.count();
                    if (!sys->PollNextEvent(&ev, sizeof ev)) break;
                    if (ev.eventType == vr::VREvent_Quit) {
                        g_ipc.count();
                        sys->AcknowledgeQuit_Exiting();  // we are leaving anyway: don't make SteamVR wait
                        g_stop = 1;
                        interrupted = true;
                    }
                }
                if (g_stop) break;
            }
            // raw -> standing once a second (it can change when SteamVR recentres); the panel stays put in Standing
            if (now >= next_r2s && !g_ipc.exhausted()) {
                next_r2s = now + 1.0;
                g_ipc.count();
                const Mat34 m = to_mat(sys->GetRawZeroPoseToStandingAbsoluteTrackingPose());
                if (m.finite()) {
                    r2s = m;
                    last_r2s = m;
                    rp = tc::raw_panel(panel, r2s);
                }
            }
            // the picture changes only when the lit dot (or phase) changes
            const int want = tc::frame_of(ph);
            if (want >= 0 && want != shown_frame && !g_ipc.exhausted()) {
                g_ipc.count();
                if (ov->SetOverlayFromFile(h, frames.paths[want].c_str()) == vr::VROverlayError_None) shown_frame = want;
                else { std::fprintf(stderr, "touchcal: SetOverlayFromFile failed, stopping\n"); exit_code = 3; break; }
            }

            // ---- sample the fingertips
            have_tips = tips_shm.read(tips);
            std::string row;
            char b[64];
            std::snprintf(b, sizeof b, "%.4f,%s,%d", t, tc::kind_name(ph.kind), ph.dot);
            row = b;
            const bool dotp = ph.kind == tc::Kind::Dot;
            vec(row, dotp ? tc::dot_position(rp, ph.dot) : Vec3{}, dotp);
            vec(row, rp.n);
            tc::Sample smp[2];
            for (int hand : {1, 0}) {  // R (index 1 in the shm) then L (index 0)
                const touch::TipHand& th = tips.hand[hand];
                const int k = hand == 1 ? 0 : 1;  // 0 = R, 1 = L
                const Vec3 tip{th.tip[0], th.tip[1], th.tip[2]}, dir{th.dir[0], th.dir[1], th.dir[2]};
                const double age = now - th.t;
                const bool fin = have_tips && touch::finite(tip) && std::isfinite(th.t);
                const bool tracked = fin && (th.flags & touch::kTipTracked) && age >= 0 && age < 0.25;
                if (have_tips) {
                    std::snprintf(b, sizeof b, ",%u,%u", unsigned(th.flags), unsigned(th.state));
                    row += b;
                    num(row, std::isfinite(th.t) ? age * 1000.0 : NAN, "%.1f");
                    vec(row, tip, fin);
                    vec(row, dir, fin && touch::finite(dir));
                } else {
                    row += ",,,,,,,,,";
                }
                float depth = NAN, dx = NAN, dy = NAN;
                if (tracked) {
                    depth = tc::depth_of(rp, tip);
                    if (dotp) {
                        const tc::Offset o = tc::offset_of(rp, ph.dot, tip);
                        dx = o.dx;
                        dy = o.dy;
                    }
                }
                num(row, depth);
                num(row, dx);
                num(row, dy);
                smp[k] = {tracked, depth, dx, dy};
            }
            for (int r = 0; r < 3; ++r) {
                num(row, last_r2s.r[r][0], "%.6f");
                num(row, last_r2s.r[r][1], "%.6f");
                num(row, last_r2s.r[r][2], "%.6f");
                num(row, r == 0 ? last_r2s.t.x : r == 1 ? last_r2s.t.y : last_r2s.t.z);
            }
            row += '\n';
            std::fputs(row.c_str(), csv);
            ++rows;
            if (dotp) {
                ++run.dot_phase_samples;
                for (int k = 0; k < 2; ++k) run.dot_phase_tracked[k] += smp[k].tracked;
                if (ph.in_window)
                    for (int k = 0; k < 2; ++k) run.win[ph.dot][k].push_back(smp[k]);
            }
            if (now >= next_flush) { std::fflush(csv); next_flush = now + 1.0; }

            next_tick += period;
            const auto nowc = std::chrono::steady_clock::now();
            if (next_tick < nowc) next_tick = nowc;
            std::this_thread::sleep_until(next_tick);
        }
        if (g_stop && !completed) interrupted = true;
    }
    max_ipc = std::max<double>(max_ipc, std::max(g_ipc.last_second(), g_ipc.used()));

    // ---- gentle teardown: hide, wait, destroy, shutdown
    if (shown) ov->HideOverlay(h);
    msleep(100);
    ov->DestroyOverlay(h);
    vr::VR_Shutdown();
    std::fclose(csv);

    // ---- summary
    const double t_end_ipc = max_ipc;
    std::string js = "{\n  \"csv\": \"" + out_path + "\",\n  \"completed\": " + (completed ? "true" : "false") +
                     ",\n  \"interrupted\": " + (interrupted ? "true" : "false") + ",\n  \"rows\": " + std::to_string(rows) +
                     ",\n  \"max_ipc_calls_per_s\": " + jnum(t_end_ipc, "%.0f") + ",\n  \"panel_standing\": {\"centre\": " +
                     jvec(panel.c) + ", \"right\": " + jvec(panel.right) + ", \"up\": " + jvec(panel.up) + ", \"normal\": " +
                     jvec(panel.n) + ", \"width_m\": " + jnum(panel.w) + ", \"height_m\": " + jnum(panel.h) + "},\n  \"head_standing\": " +
                     jmat(head) + ",\n  \"raw_to_standing_first\": " + jmat(r2s_first) + ",\n  \"raw_to_standing_last\": " + jmat(r2s) +
                     ",\n  \"tracked_fraction\": {\"R\": " +
                     jnum(run.dot_phase_samples ? double(run.dot_phase_tracked[0]) / run.dot_phase_samples : NAN, "%.4f") + ", \"L\": " +
                     jnum(run.dot_phase_samples ? double(run.dot_phase_tracked[1]) / run.dot_phase_samples : NAN, "%.4f") +
                     "},\n  \"dots\": [";
    std::printf("touchcal: %s, %ld samples, max %.0f IVR calls/s, csv %s\n",
                completed ? "complete" : (interrupted ? "stopped early" : "ended early"), rows, max_ipc, out_path.c_str());
    std::printf("  last 3 s of each dot; depth + = in front of the panel; hit = |depth|<1 cm and error<1.5 cm\n");
    std::printf("  dot            hand  n  tracked  depth med [p10..p90] mm   err med mm  hit\n");
    const Panel rpl = tc::raw_panel(panel, r2s);
    for (int d = 0; d < tc::kNumDots; ++d) {
        js += d ? ",\n    " : "\n    ";
        js += "{\"index\": " + std::to_string(d) + ", \"name\": \"" + tc::dot_name(d) + "\", \"centre_raw\": " +
              jvec(tc::dot_position(rpl, d)) + ", \"centre_standing\": " + jvec(tc::dot_position(panel, d));
        for (int k = 0; k < 2; ++k) {
            const tc::HandStats s = tc::summarize(run.win[d][k]);
            js += std::string(", \"") + (k ? "L" : "R") + "\": " + jstats(s);
            if (k == 0) {
                if (s.n_tracked > 0)
                    std::printf("  %d %-12s  R   %3d  %4.0f%%   %+6.1f [%+6.1f..%+6.1f]   %6.1f   %3.0f%%\n", d + 1, tc::dot_name(d), s.n,
                                s.tracked_frac * 100, s.depth_med * 1000, s.depth_p10 * 1000, s.depth_p90 * 1000, s.err_med_mm, s.frac_touch * 100);
                else
                    std::printf("  %d %-12s  R   %3d  %4.0f%%   (no tracked samples)\n", d + 1, tc::dot_name(d), s.n, std::isfinite(s.tracked_frac) ? s.tracked_frac * 100 : 0.0);
            }
        }
        js += "}";
    }
    js += "\n  ]\n}\n";
    const std::string jp = summary_path(out_path);
    if (write_atomic(jp, js.data(), js.size())) std::printf("  summary: %s\n", jp.c_str());
    else std::fprintf(stderr, "touchcal: can't write %s\n", jp.c_str());
    if (run.dot_phase_samples)
        std::printf("  tracked fraction over the dot phase: R %.0f%%  L %.0f%%\n", 100.0 * run.dot_phase_tracked[0] / run.dot_phase_samples,
                    100.0 * run.dot_phase_tracked[1] / run.dot_phase_samples);
    return exit_code;
}
