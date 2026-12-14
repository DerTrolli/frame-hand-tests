// trolli_mode.h: the one input mode switch shared by Trolli Tools, gazed and the UmeFrame driver.
// /dev/shm/trolli-mode, 16 bytes, little-endian, seqlocked (seq odd while a writer is writing):
//   0 u32 magic 'TRM1'   4 u32 seq   8 u32 mode (0 hand laser, 1 gaze select, 2 touch)   12 u32 previous mode
// Written by the Trolli Tools menu and by gazed (double blink: to gaze, and back to the previous mode).
// The driver reads it every frame. With no file (nothing installed), mode() is Unknown and the driver
// keeps its driver.txt behaviour.
#pragma once

#include <atomic>
#include <cstdint>
#include <cstring>
#include <ctime>

#include <fcntl.h>
#include <sys/mman.h>
#include <sys/stat.h>
#include <unistd.h>

namespace trolli {

enum class Mode : uint32_t { Hand = 0, Gaze = 1, Touch = 2, Unknown = 0xffffffffu };

class ModeReader {
public:
    static constexpr const char* kPath = "/dev/shm/trolli-mode";
    static constexpr uint32_t kMagic = 0x314D5254;  // "TRM1"

    ~ModeReader() {
        if (map_) ::munmap(const_cast<unsigned char*>(map_), 16);
    }

    // The current mode, or Unknown without the file. Cheap: one mapping, a few loads per call;
    // the file is looked for at most once a second while it's missing.
    Mode mode() {
        if (!map_ && !try_open()) return Mode::Unknown;
        uint32_t magic;
        std::memcpy(&magic, map_, 4);
        if (magic != kMagic) return Mode::Unknown;
        for (int i = 0; i < 4; ++i) {
            uint32_t s1, m, s2;
            std::memcpy(&s1, map_ + 4, 4);
            if (s1 & 1u) continue;
            std::atomic_thread_fence(std::memory_order_acquire);
            std::memcpy(&m, map_ + 8, 4);
            std::atomic_thread_fence(std::memory_order_acquire);
            std::memcpy(&s2, map_ + 4, 4);
            if (s1 == s2) {
                last_ = m <= 2 ? static_cast<Mode>(m) : Mode::Unknown;
                return last_;
            }
        }
        return last_;
    }

private:
    bool try_open() {
        timespec now{};
        clock_gettime(CLOCK_MONOTONIC, &now);
        if (now.tv_sec == last_try_) return false;
        last_try_ = now.tv_sec;
        const int fd = ::open(kPath, O_RDONLY | O_CLOEXEC);
        if (fd < 0) return false;
        struct stat st {};
        if (::fstat(fd, &st) != 0 || st.st_size < 16) {
            ::close(fd);
            return false;
        }
        void* m = ::mmap(nullptr, 16, PROT_READ, MAP_SHARED, fd, 0);
        ::close(fd);
        if (m == MAP_FAILED) return false;
        map_ = static_cast<const unsigned char*>(m);
        return true;
    }
    const unsigned char* map_ = nullptr;
    time_t last_try_ = -1;
    Mode last_ = Mode::Unknown;
};

}  // namespace trolli
