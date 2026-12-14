// trolli_tools_core.h: the parts of the Trolli Tools menu that don't need SteamVR (tested natively).
// Button layout matches make_ui.py; the writer is the C++ twin of trollimode.py's TrolliMode.set().
#pragma once

#include <atomic>
#include <cstdint>
#include <cstdio>
#include <cstring>
#include <string>

#include <fcntl.h>
#include <sys/mman.h>
#include <sys/stat.h>
#include <unistd.h>

namespace trolli {

// make_ui.py: 1200x600, three buttons of 333 px with 40 px gaps after a 60 px margin, rows 170..430.
constexpr float kW = 1200, kH = 600, kMargin = 60, kGap = 40, kBW = 333, kY0 = 170, kY1 = 430;
constexpr const char* kNames[4] = {"hand", "gaze", "touch", "gaze+touch"};

// Which button a mouse point hits (-1 for none). The band is symmetric, so it doesn't matter whether
// SteamVR counts y from the top or the bottom.
inline int button_at(float x, float y) {
    if (y < kY0 || y > kY1) return -1;
    for (int i = 0; i < 3; ++i) {
        const float x0 = kMargin + i * (kBW + kGap);
        if (x >= x0 && x <= x0 + kBW) return i;
    }
    return -1;
}

class ModeFile {
public:
    static constexpr uint32_t kMagic = 0x314D5254;  // "TRM1"

    // Opens (creating if needed) the shm file; a new or bad file starts from the persisted choice.
    bool open(const std::string& path, const std::string& persist) {
        persist_ = persist;
        const int fd = ::open(path.c_str(), O_RDWR | O_CREAT | O_CLOEXEC, 0644);
        if (fd < 0) return false;
        struct stat st {};
        bool fresh = ::fstat(fd, &st) == 0 && st.st_size < 16;
        if (fresh && ::ftruncate(fd, 16) != 0) {
            ::close(fd);
            return false;
        }
        void* m = ::mmap(nullptr, 16, PROT_READ | PROT_WRITE, MAP_SHARED, fd, 0);
        ::close(fd);
        if (m == MAP_FAILED) return false;
        map_ = static_cast<unsigned char*>(m);
        if (fresh || load(0) != kMagic) {
            const uint32_t mode = persisted();
            store(8, mode);
            store(12, mode & ~1u);
            store(4, 0);
            store(0, kMagic);
        }
        return true;
    }
    ~ModeFile() {
        if (map_) ::munmap(map_, 16);
    }

    uint32_t mode() const {
        for (int i = 0; i < 8; ++i) {
            const uint32_t s1 = load(4);
            if (s1 & 1u) continue;
            std::atomic_thread_fence(std::memory_order_acquire);
            const uint32_t m = load(8);
            std::atomic_thread_fence(std::memory_order_acquire);
            if (load(4) == s1) return m;
        }
        return load(8);
    }

    void set(uint32_t mode) {
        const uint32_t cur = mode_or_hand();
        if (mode == cur || mode > 3) return;
        const uint32_t seq = load(4) & ~1u;
        store(4, seq + 1);
        std::atomic_thread_fence(std::memory_order_release);
        store(8, mode);
        store(12, cur);
        std::atomic_thread_fence(std::memory_order_release);
        store(4, seq + 2);
        save(mode);
    }

    // A menu button: 0 hand laser (gaze and touch off), 1 toggles gaze, 2 toggles touch. Returns the new mode.
    uint32_t press(int button) {
        const uint32_t cur = mode_or_hand();
        const uint32_t next = button == 0 ? 0u : cur ^ (button == 1 ? 1u : 2u);
        set(next);
        return next;
    }

private:
    uint32_t mode_or_hand() const {
        const uint32_t m = mode();
        return m <= 3 ? m : 0;
    }
    uint32_t persisted() const {
        FILE* f = std::fopen(persist_.c_str(), "r");
        if (!f) return 0;
        char buf[16] = {};
        const size_t n = std::fread(buf, 1, sizeof buf - 1, f);
        std::fclose(f);
        std::string s(buf, n);
        while (!s.empty() && (s.back() == '\n' || s.back() == ' ')) s.pop_back();
        for (uint32_t i = 0; i < 4; ++i)
            if (s == kNames[i]) return i;
        return 0;
    }
    void save(uint32_t mode) const {
        const auto slash = persist_.rfind('/');
        if (slash != std::string::npos) ::mkdir(persist_.substr(0, slash).c_str(), 0755);  // parent of the dir exists (~/.config)
        const std::string tmp = persist_ + ".tmp";
        FILE* f = std::fopen(tmp.c_str(), "w");
        if (!f) return;
        std::fprintf(f, "%s\n", kNames[mode]);
        std::fclose(f);
        std::rename(tmp.c_str(), persist_.c_str());
    }
    uint32_t load(int off) const {
        uint32_t v;
        std::memcpy(&v, map_ + off, 4);
        return v;
    }
    void store(int off, uint32_t v) { std::memcpy(map_ + off, &v, 4); }

    unsigned char* map_ = nullptr;
    std::string persist_;
};

}  // namespace trolli
