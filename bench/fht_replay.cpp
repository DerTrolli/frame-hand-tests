// fht_replay: replays recorded Steam Frame camera clips (record_poses.py sessions) through UmeFrame's real tracking
// backend, the way fht-trackerd drives it, and writes every tracked/untracked hand per frame set to a CSV.
//
//   fht_replay --session DIR --conf handtracking.conf --out results.csv [--pose id] [--map 4=slam_left,5=slam_right]
//              [--models DIR] [--backend name] [--stats stats.json] [--max-sets N]
//
// Same pieces as trackerd.cpp: ExposureClassifier (16x16 brightness grid) -> FrameSetBuilder (set_expected = cameras seen
// in the last second of STREAM time) -> make_tracker + select_tracking_model (UmeFrame 1.2; older: resolve_backend), init on the first set's rig, public-UmeTrack fallback
// when Quest models fail, head_valid=false (so 1.2's room-space motion filter and upsampling are not exercised). Not reproduced: wall-clock start-up drop (first 500 ms), fast_hands_max_rate.
#include <zlib.h>

#include <algorithm>
#include <cmath>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <fstream>
#include <functional>
#include <map>
#include <memory>
#include <set>
#include <sstream>
#include <string>
#include <vector>

#include "backends/backend.h"
#include "common/config.h"
#include "common/frame_calibration.h"
#include "common/json.h"
#include "daemon/frame_sets.h"

using namespace fht;

namespace {

const char* const kRoleOrder[] = {"slam_left", "slam_right", "upper_left", "upper_right"};

[[noreturn]] void die(const std::string& m) {
    std::fprintf(stderr, "fht_replay: %s\n", m.c_str());
    std::exit(1);
}

// Sequential reader over a zlib stream (cam<N>.raw.z); restarts if asked for an earlier offset.
class RawStream {
public:
    explicit RawStream(std::string path) : path_(std::move(path)) { open(); }
    ~RawStream() { close(); }
    // Reads `size` bytes at uncompressed offset `off`.
    bool read(uint64_t off, size_t size, std::vector<uint8_t>& out) {
        if (off < pos_) { close(); open(); }
        std::vector<uint8_t> skip(1 << 16);
        while (pos_ < off) {
            size_t n = static_cast<size_t>(std::min<uint64_t>(off - pos_, skip.size()));
            if (!take(skip.data(), n)) return false;
        }
        out.resize(size);
        return take(out.data(), size);
    }

private:
    void open() {
        f_ = std::fopen(path_.c_str(), "rb");
        if (!f_) die("can't open " + path_);
        std::memset(&z_, 0, sizeof(z_));
        if (inflateInit(&z_) != Z_OK) die("inflateInit");
        zinit_ = true;
        pos_ = 0;
        eof_ = false;
        in_.resize(1 << 16);
        z_.avail_in = 0;
    }
    void close() {
        if (zinit_) inflateEnd(&z_);
        zinit_ = false;
        if (f_) std::fclose(f_);
        f_ = nullptr;
    }
    bool take(uint8_t* dst, size_t n) {
        z_.next_out = dst;
        z_.avail_out = static_cast<uInt>(n);
        while (z_.avail_out > 0) {
            if (z_.avail_in == 0) {
                if (eof_) return false;
                z_.avail_in = static_cast<uInt>(std::fread(in_.data(), 1, in_.size(), f_));
                z_.next_in = in_.data();
                if (z_.avail_in == 0) { eof_ = true; return false; }
            }
            int rc = inflate(&z_, Z_NO_FLUSH);
            if (rc == Z_STREAM_END) {
                if (z_.avail_out > 0) return false;
                break;
            }
            if (rc != Z_OK && rc != Z_BUF_ERROR) return false;
        }
        pos_ += n;
        return true;
    }
    std::string path_;
    FILE* f_ = nullptr;
    z_stream z_{};
    bool zinit_ = false, eof_ = false;
    std::vector<uint8_t> in_;
    uint64_t pos_ = 0;
};

struct Row {
    int node;
    int64_t ts;
    int w, h;
    uint64_t off;
    size_t order;
};

std::vector<Row> read_frames_csv(const std::string& path) {
    std::ifstream f(path);
    if (!f) die("can't open " + path);
    std::string line;
    std::getline(f, line);  // header: node,seq,timestamp_ns,width,height,file_offset
    std::vector<Row> rows;
    while (std::getline(f, line)) {
        if (line.empty()) continue;
        std::vector<std::string> c;
        std::stringstream ss(line);
        std::string t;
        while (std::getline(ss, t, ',')) c.push_back(t);
        if (c.size() < 6) continue;
        Row r;
        r.node = std::atoi(c[0].c_str());
        r.ts = std::atoll(c[2].c_str());
        r.w = std::atoi(c[3].c_str());
        r.h = std::atoi(c[4].c_str());
        r.off = std::strtoull(c[5].c_str(), nullptr, 10);
        r.order = rows.size();
        rows.push_back(r);
    }
    return rows;
}

struct Image {
    int camera = 0;
    int64_t ts = 0;
    int w = 0, h = 0;
    std::vector<uint8_t> px;
};


}  // namespace

int main(int argc, char** argv) {
    std::string session, conf, out_path, only_pose, map_arg, models, backend_override, stats_path;
    long max_sets = 0;
    for (int i = 1; i < argc; ++i) {
        auto next = [&]() -> std::string { if (i + 1 >= argc) die("missing value after " + std::string(argv[i])); return argv[++i]; };
        std::string a = argv[i];
        if (a == "--session") session = next();
        else if (a == "--conf") conf = next();
        else if (a == "--out") out_path = next();
        else if (a == "--pose") only_pose = next();
        else if (a == "--map") map_arg = next();
        else if (a == "--models") models = next();
        else if (a == "--backend") backend_override = next();
        else if (a == "--stats") stats_path = next();
        else if (a == "--max-sets") max_sets = std::atol(next().c_str());
        else die("usage: fht_replay --session DIR --conf FILE --out FILE [--pose id] [--map node=role,...] [--models DIR] [--backend name] [--stats FILE]");
    }
    if (session.empty() || out_path.empty()) die("--session and --out are required");

    Config cfg;
    if (!conf.empty() && !cfg.load(conf)) die("can't read conf " + conf);
    if (models.empty()) {
        // FHT_BENCH_MODELS: the bench's own models folder (mediapipe/ and, if built, umetrack/)
        const char* env = std::getenv("FHT_BENCH_MODELS");
        if (env && *env) models = env;
    }
    if (!models.empty()) {
        // A conf copied from the headset names the headset's paths: always point every model folder here instead.
        cfg.set("models_dir", models);
        cfg.set("mediapipe_models", models + "/mediapipe");
        cfg.set("umetrack_models", models + "/umetrack");
        cfg.set("mediapipe_meta_detector_model", models + "/umetrack/det_v81_int8.onnx");
    }

    // ---- manifest
    std::string text, err;
    {
        std::ifstream f(session + "/manifest.json");
        if (!f) die("no manifest.json in " + session);
        std::stringstream ss;
        ss << f.rdbuf();
        text = ss.str();
    }
    json::Value manifest;
    if (!json::parse(text, manifest, err)) die("manifest.json: " + err);
    const json::Value* poses = &manifest["poses"];
    const json::Value* mcams = &manifest["cameras"];
    if (!poses->is_array()) die("manifest.json has no poses");

    // ---- calibration
    FrameCalibration calib;
    {
        std::string e;
        std::string dev_cfg = cfg.get_path("device_config", "");
        if (!load_frame_calibration(session + "/xrservice.json", dev_cfg, calib, e)) die("calibration: " + e);
        double roll = cfg.get_double("camera_rig_roll_deg", 0), pitch = cfg.get_double("camera_rig_pitch_deg", 0),
               yaw = cfg.get_double("camera_rig_yaw_deg", 0);
        if (roll != 0 || pitch != 0 || yaw != 0) {
            auto axis = [](Vec3 a, double deg) {
                float h = static_cast<float>(deg * 3.14159265358979 / 360.0);
                return Quat{std::cos(h), a.x * std::sin(h), a.y * std::sin(h), a.z * std::sin(h)};
            };
            Pose fix{{0, 0, 0}, axis({0, 1, 0}, yaw) * axis({1, 0, 0}, pitch) * axis({0, 0, 1}, -roll)};
            for (auto& c : calib.cameras) c.head_from_camera = fix * c.head_from_camera;
        }
    }

    // ---- node -> camera role. Priority: --map, manifest cameras[node].role, else ascending node order = rig order
    // (slam_left, slam_right, upper_left, upper_right). "ignore" drops a node (e.g. the duplicate upper_left node).
    std::map<int, std::string> node_role;
    std::vector<int> manifest_nodes;
    if (mcams && mcams->is_object())
        for (auto& [k, v] : mcams->obj) {
            int node = std::atoi(k.c_str());
            manifest_nodes.push_back(node);
            std::string r = v["role"].string();
            if (!r.empty()) node_role[node] = r;
        }
    if (!map_arg.empty()) {
        std::stringstream ss(map_arg);
        std::string item;
        while (std::getline(ss, item, ',')) {
            size_t eq = item.find('=');
            if (eq == std::string::npos) die("bad --map item " + item);
            node_role[std::atoi(item.substr(0, eq).c_str())] = item.substr(eq + 1);
        }
    }
    std::sort(manifest_nodes.begin(), manifest_nodes.end());
    {
        size_t k = 0;
        for (int n : manifest_nodes) {
            if (node_role.count(n)) continue;
            while (k < 4 && [&] { for (auto& kv : node_role) if (kv.second == kRoleOrder[k]) return true; return false; }()) ++k;
            node_role[n] = k < 4 ? kRoleOrder[k++] : "ignore";
        }
    }
    std::vector<std::string> roles;  // rig order
    for (const char* r : kRoleOrder)
        for (auto& [n, role] : node_role) if (role == r) { roles.push_back(r); break; }
    for (auto& [n, role] : node_role)
        if (role != "ignore" && std::find(roles.begin(), roles.end(), role) == roles.end()) roles.push_back(role);
    std::map<int, int> node_cam;
    for (auto& [n, role] : node_role) {
        auto it = std::find(roles.begin(), roles.end(), role);
        node_cam[n] = it == roles.end() ? -1 : static_cast<int>(it - roles.begin());
    }
    for (auto& [n, role] : node_role) std::fprintf(stderr, "fht_replay: node %d = %s\n", n, role.c_str());

    std::string backend_choice = backend_override.empty() ? cfg.get_string("backend", "auto") : backend_override;

    std::ofstream out(out_path);
    if (!out) die("can't write " + out_path);
    out << "pose_id,timestamp_ns,side,tracked,confidence,ncams";
    static const char* kJ[] = {"palm", "wrist", "thumb_mc", "thumb_prox", "thumb_dist", "thumb_tip", "index_mc", "index_prox",
                               "index_int", "index_dist", "index_tip", "middle_mc", "middle_prox", "middle_int",
                               "middle_dist", "middle_tip", "ring_mc", "ring_prox", "ring_int", "ring_dist", "ring_tip",
                               "little_mc", "little_prox", "little_int", "little_dist", "little_tip"};
    for (int j = 0; j < kJointCount; ++j) out << ',' << kJ[j] << "_x," << kJ[j] << "_y," << kJ[j] << "_z";
    out << '\n';

    std::string stats_json = "{\"poses\":{";
    bool first_stat = true;
    int rc = 0;

    for (const json::Value& p : poses->arr) {
        std::string id = p["id"].string();
        if (!only_pose.empty() && id != only_pose) continue;
        std::string pdir = session + "/" + id;
        auto rows = read_frames_csv(pdir + "/frames.csv");
        std::stable_sort(rows.begin(), rows.end(), [](const Row& a, const Row& b) { return a.ts < b.ts; });

        std::map<int, std::unique_ptr<RawStream>> streams;
        ExposureClassifier classifier;
        FrameSetBuilder builder(1);
        std::map<uint64_t, std::shared_ptr<Image>> pending;
        std::map<int, int64_t> last_seen;
        std::vector<std::vector<std::shared_ptr<Image>>> sets;  // collected, then tracked in order
        uint64_t token = 0, frames = 0, scene = 0, dark = 0, unknown = 0;
        std::map<int, int> cam_scene, cam_dark;
        int64_t t_first = rows.empty() ? 0 : rows.front().ts, t_last = rows.empty() ? 0 : rows.back().ts;

        auto emit = [&](const FrameSet& s) {
            std::vector<std::shared_ptr<Image>> imgs;
            for (auto& m : s.members) {
                auto it = pending.find(m.token);
                if (it != pending.end()) { imgs.push_back(it->second); pending.erase(it); }
            }
            if (!imgs.empty()) sets.push_back(std::move(imgs));
        };

        // Tracking runs on each set as soon as it's emitted, so only a few images are held in memory.
        std::unique_ptr<Backend> backend;
        bool backend_ready = false;
        CameraRig rig_used;
        uint64_t n_sets = 0;
        auto track = [&](std::vector<std::shared_ptr<Image>>& set) {
            if (!backend_ready) {
                // Rig as the daemon builds it: every camera, size from the images (manifest sizes if a camera is missing).
                CameraRig r;
                for (auto& name : roles) {
                    CameraCalibration c;
                    c.name = name;
                    if (const FrameCamera* fc = calib.find(name)) {
                        c.calibrated = true;
                        c.kb4 = fc->kb4;
                        c.head_from_camera = fc->head_from_camera;
                    }
                    r.cameras.push_back(c);
                }
                for (auto& img : set)
                    if (img->camera < static_cast<int>(r.cameras.size())) {
                        CameraCalibration& c = r.cameras[img->camera];
                        c.width = img->w;
                        c.height = img->h;
                        const FrameCamera* fc = calib.find(c.name);
                        if (fc && (fc->width != img->w || fc->height != img->h)) {
                            std::fprintf(stderr, "fht_replay: %s: calibration is %dx%d but frames are %dx%d; not using it\n",
                                         c.name.c_str(), fc->width, fc->height, img->w, img->h);
                            c.calibrated = false;
                        }
                    }
                // As trackerd does it (UmeFrame 1.2): the tracker is always UmeTrack's backend; `backend` only picks the
                // model files (auto | meta | umetrack), or a test source (null | synthetic).
                std::string e;
                const bool test_source = backend_choice == "synthetic" || backend_choice == "null";
                backend = test_source ? make_test_tracker(backend_choice == "synthetic") : make_tracker();
                if (!backend) { std::fprintf(stderr, "fht_replay: tracker not built; using null\n"); backend = make_test_tracker(false); }
                Config bcfg = cfg;
                const bool meta = backend->name() == "umetrack" && select_tracking_model(backend_choice, bcfg);
                bool started = backend->init(r, bcfg, e);
                if (!started && meta) {
                    std::fprintf(stderr, "fht_replay: Quest models failed (%s), trying public UmeTrack\n", e.c_str());
                    backend = make_tracker();
                    bcfg = cfg;
                    bcfg.set("umetrack_model", "int8");
                    select_tracking_model("umetrack", bcfg);
                    e.clear();
                    started = backend->init(r, bcfg, e);
                }
                if (!started) die("backend " + backend->name() + " failed to start: " + e);
                std::fprintf(stderr, "fht_replay: pose %s: backend %s started\n", id.c_str(), backend->name().c_str());
                backend_ready = true;
                rig_used = r;
            }
            BackendInput in;
            for (auto& img : set) {
                CameraFrame f;
                f.camera_index = img->camera;
                f.timestamp_ns = img->ts;
                f.width = img->w;
                f.height = img->h;
                f.stride = img->w;
                f.data = img->px.data();
                in.frames.push_back(f);
            }
            in.head_valid = false;
            BackendOutput o = backend->process(in);
            int64_t ts = in.frames.empty() ? 0 : in.frames[0].timestamp_ns;
            for (int k = 0; k < 2; ++k) {
                const HandState& h = o.hands[k];
                out << id << ',' << ts << ',' << (k == 0 ? "left" : "right") << ',' << (h.tracked ? 1 : 0) << ','
                    << h.confidence << ',' << set.size();
                for (int j = 0; j < kJointCount; ++j) {
                    Vec3 v = h.tracked ? h.joints[j].pose.position : Vec3{0, 0, 0};
                    out << ',' << v.x << ',' << v.y << ',' << v.z;
                }
                out << '\n';
            }
            ++n_sets;
        };
        auto drain = [&]() {
            for (auto& s : sets) { if (!max_sets || static_cast<long>(n_sets) < max_sets) track(s); }
            sets.clear();
        };

        for (const Row& r : rows) {
            ++frames;
            auto nc = node_cam.find(r.node);
            if (nc == node_cam.end() || nc->second < 0) continue;
            int cam = nc->second;
            auto& st = streams[r.node];
            if (!st) st = std::make_unique<RawStream>(pdir + "/cam" + std::to_string(r.node) + ".raw.z");
            auto img = std::make_shared<Image>();
            if (!st->read(r.off, static_cast<size_t>(r.w) * r.h, img->px)) {
                std::fprintf(stderr, "fht_replay: %s: short read for node %d at offset %llu\n", id.c_str(), r.node,
                             static_cast<unsigned long long>(r.off));
                break;
            }
            img->camera = cam;
            img->ts = r.ts;
            img->w = r.w;
            img->h = r.h;
            uint32_t sum = 0;  // same 16x16 brightness grid as trackerd
            for (int gy = 0; gy < 16; ++gy)
                for (int gx = 0; gx < 16; ++gx) sum += img->px[static_cast<size_t>((gy * 2 + 1) * r.h / 32) * r.w + (gx * 2 + 1) * r.w / 32];
            FrameKind k = classifier.classify(cam, r.ts, sum / 256.0f);
            if (k == FrameKind::Dark) { ++dark; ++cam_dark[cam]; }
            if (k != FrameKind::Scene) {
                if (k == FrameKind::Unknown) ++unknown;
                builder.absent(cam, r.ts, emit);
                drain();
                continue;
            }
            ++scene;
            ++cam_scene[cam];
            last_seen[cam] = r.ts;
            uint64_t tok = ++token;
            pending[tok] = img;
            int active = 0;
            for (auto& [c, when] : last_seen) active += (r.ts - when) < 1'000'000'000LL;
            builder.set_expected(active > 0 ? active : 1);
            builder.add(SetMember{cam, r.ts, tok}, emit);
            while (pending.size() > 32) pending.erase(pending.begin());
            drain();
        }
        // End of clip: nothing more arrives, so flush what the builder still holds with a far-future absent marker.
        for (int c = 0; c < static_cast<int>(roles.size()); ++c) builder.absent(c, t_last + 1'000'000'000LL, emit);
        drain();
        if (!backend_ready) std::fprintf(stderr, "fht_replay: pose %s: no frame sets (backend never started)\n", id.c_str());

        double dur = (t_last - t_first) * 1e-9;
        std::fprintf(stderr,
                     "fht_replay: pose %s: frames=%llu scene=%llu dark=%llu unknown=%llu sets=%llu (full %llu, partial %llu) "
                     "over %.2f s = %.1f sets/s\n",
                     id.c_str(), (unsigned long long)frames, (unsigned long long)scene, (unsigned long long)dark,
                     (unsigned long long)unknown, (unsigned long long)n_sets, (unsigned long long)builder.full_sets(),
                     (unsigned long long)builder.partial_sets(), dur, dur > 0 ? n_sets / dur : 0.0);
        char buf[512];
        std::snprintf(buf, sizeof(buf),
                      "%s\"%s\":{\"frames\":%llu,\"scene\":%llu,\"dark\":%llu,\"unknown\":%llu,\"sets\":%llu,\"full_sets\":%llu,"
                      "\"partial_sets\":%llu,\"duration_s\":%.4f,\"sets_per_s\":%.3f,\"cameras\":%zu,\"backend\":\"%s\"}",
                      first_stat ? "" : ",", id.c_str(), (unsigned long long)frames, (unsigned long long)scene,
                      (unsigned long long)dark, (unsigned long long)unknown, (unsigned long long)n_sets,
                      (unsigned long long)builder.full_sets(), (unsigned long long)builder.partial_sets(), dur,
                      dur > 0 ? n_sets / dur : 0.0, roles.size(), backend ? backend->name().c_str() : "none");
        stats_json += buf;
        first_stat = false;
    }
    stats_json += "}}\n";
    if (!stats_path.empty()) std::ofstream(stats_path) << stats_json;
    return rc;
}
