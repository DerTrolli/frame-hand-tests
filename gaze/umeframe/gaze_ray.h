// gaze_ray.h: reads the calibrated gaze ray that gazepinch's gazed.py publishes in /dev/shm/gazepinch-ray.
// Header-only, Linux only (the Frame). Used by UmeFrame's SteamVR driver for gaze_aim.
//
// Layout (32 bytes, little-endian; a seqlock: seq is odd while gazed writes):
//   0 u32 magic 'GZP1'   4 u32 seq   8 f64 t (CLOCK_MONOTONIC_RAW s)   16 f32 yaw (deg, +left)
//   20 f32 pitch (deg, +up)   24 u32 flags (bit 0 valid, 1 held through a blink, 2 calibrated)
#pragma once

#include <atomic>
#include <cmath>
#include <cstdint>
#include <cstring>
#include <ctime>

#include <fcntl.h>
#include <sys/mman.h>
#include <sys/stat.h>
#include <unistd.h>

namespace gazepinch {

struct Ray {
    double t = 0;     // eye sample time, CLOCK_MONOTONIC_RAW seconds
    float yaw = 0;    // degrees, head-relative, + = left
    float pitch = 0;  // degrees, head-relative, + = up
    uint32_t flags = 0;
};

class RayReader {
public:
    static constexpr const char* kPath = "/dev/shm/gazepinch-ray";
    static constexpr uint32_t kMagic = 0x31505A47;  // "GZP1"
    static constexpr size_t kSize = 32;

    ~RayReader() { close_map(); }

    // The latest ray if it's valid and at most max_age_s old. Opens (or reopens) the file as needed,
    // at most once a second, so a missing gazed costs nothing.
    bool latest(Ray& out, double max_age_s = 0.25) {
        if (!map_ && !try_open()) return false;
        struct stat st {};
        if (fstat_ok_ && (::stat(kPath, &st) != 0 || st.st_ino != ino_)) {  // gazed restarted: new file
            close_map();
            if (!try_open()) return false;
        }
        uint32_t magic;
        std::memcpy(&magic, map_, 4);
        if (magic != kMagic) return false;
        Ray r;
        for (int tries = 0; tries < 4; ++tries) {
            const uint32_t s1 = seq();
            if (s1 & 1u) continue;
            std::atomic_thread_fence(std::memory_order_acquire);
            std::memcpy(&r.t, map_ + 8, 8);
            std::memcpy(&r.yaw, map_ + 16, 4);
            std::memcpy(&r.pitch, map_ + 20, 4);
            std::memcpy(&r.flags, map_ + 24, 4);
            std::atomic_thread_fence(std::memory_order_acquire);
            if (seq() == s1) {
                if (!(r.flags & 1u) || !std::isfinite(r.yaw) || !std::isfinite(r.pitch)) return false;
                timespec now{};
                clock_gettime(CLOCK_MONOTONIC_RAW, &now);
                const double age = double(now.tv_sec) + now.tv_nsec * 1e-9 - r.t;
                if (age < -0.05 || age > max_age_s) return false;
                out = r;
                return true;
            }
        }
        return false;
    }

    // Head-relative rotation of the ray (w, x, y, z): yaw about +Y, then pitch about +X, so the
    // forward axis -Z ends up along the gaze. Multiply the head's orientation by it.
    static void rotation(const Ray& r, float q[4]) {
        const float y = r.yaw * float(M_PI) / 360.0f, p = r.pitch * float(M_PI) / 360.0f;  // half angles
        const float cy = std::cos(y), sy = std::sin(y), cp = std::cos(p), sp = std::sin(p);
        // (cy, 0, sy, 0) * (cp, sp, 0, 0)
        q[0] = cy * cp;
        q[1] = cy * sp;
        q[2] = sy * cp;
        q[3] = -sy * sp;
    }

private:
    uint32_t seq() const {
        uint32_t s;
        std::memcpy(&s, map_ + 4, 4);
        return s;
    }
    bool try_open() {
        timespec now{};
        clock_gettime(CLOCK_MONOTONIC, &now);
        if (now.tv_sec == last_try_) return false;
        last_try_ = now.tv_sec;
        const int fd = ::open(kPath, O_RDONLY | O_CLOEXEC);
        if (fd < 0) return false;
        struct stat st {};
        if (::fstat(fd, &st) != 0 || size_t(st.st_size) < kSize) {
            ::close(fd);
            return false;
        }
        void* m = ::mmap(nullptr, kSize, PROT_READ, MAP_SHARED, fd, 0);
        ::close(fd);
        if (m == MAP_FAILED) return false;
        map_ = static_cast<const unsigned char*>(m);
        ino_ = st.st_ino;
        fstat_ok_ = true;
        return true;
    }
    void close_map() {
        if (map_) ::munmap(const_cast<unsigned char*>(map_), kSize);
        map_ = nullptr;
        fstat_ok_ = false;
    }

    const unsigned char* map_ = nullptr;
    ino_t ino_ = 0;
    bool fstat_ok_ = false;
    time_t last_try_ = -1;
};

}  // namespace gazepinch
