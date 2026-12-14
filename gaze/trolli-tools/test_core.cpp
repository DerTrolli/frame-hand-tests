// Native tests for trolli_tools_core.h: button hit areas and the mode file (same layout trollimode.py uses).
#include "trolli_tools_core.h"

#include <cstdio>
#include <cstdlib>
#include <fstream>
#include <string>

static int fails = 0;
#define CHECK(c) do { if (!(c)) { std::printf("FAIL %s:%d %s\n", __FILE__, __LINE__, #c); ++fails; } } while (0)

static std::string slurp(const std::string& p) {
    std::ifstream f(p);
    std::string s;
    std::getline(f, s);
    return s;
}

int main() {
    // Buttons: centres hit, gaps and the bands above/below miss.
    CHECK(trolli::button_at(60 + 166, 300) == 0);
    CHECK(trolli::button_at(600, 300) == 1);
    CHECK(trolli::button_at(1200 - 60 - 166, 300) == 2);
    CHECK(trolli::button_at(60 + 333 + 20, 300) == -1);  // gap
    CHECK(trolli::button_at(600, 100) == -1);
    CHECK(trolli::button_at(600, 500) == -1);
    CHECK(trolli::button_at(10, 300) == -1);

    char dir[] = "/tmp/trolli-test-XXXXXX";
    if (!mkdtemp(dir)) return 1;
    const std::string shm = std::string(dir) + "/mode-shm", persist = std::string(dir) + "/cfg/mode";
    {
        std::ofstream(std::string(dir) + "/seed") << "";
    }
    // Fresh file with nothing persisted: hand.
    {
        trolli::ModeFile f;
        CHECK(f.open(shm, persist));
        CHECK(f.mode() == 0);
        f.set(2);
        CHECK(f.mode() == 2);
        CHECK(slurp(persist) == "touch");
        f.set(1);
        CHECK(f.mode() == 1);
        f.set(7);  // ignored
        CHECK(f.mode() == 1);
        CHECK(f.press(2) == 3);  // gaze + touch
        CHECK(slurp(persist) == "gaze+touch");
        CHECK(f.press(1) == 2);
        CHECK(f.press(0) == 0);
        CHECK(f.press(1) == 1);
    }
    // Raw layout: magic, even seq, mode gaze, previous touch.
    {
        std::ifstream in(shm, std::ios::binary);
        uint32_t w[4];
        in.read(reinterpret_cast<char*>(w), 16);
        CHECK(w[0] == 0x314D5254u);
        CHECK((w[1] & 1u) == 0);
        CHECK(w[2] == 1 && w[3] == 0);
    }
    // A new shm (after a reboot) starts from the persisted choice; gaze is never restored as "previous".
    std::remove(shm.c_str());
    {
        std::ofstream(persist) << "touch\n";
        trolli::ModeFile f;
        CHECK(f.open(shm, persist));
        CHECK(f.mode() == 2);
    }
    std::string cmd = std::string("rm -rf ") + dir;
    if (std::system(cmd.c_str()) != 0) ++fails;
    std::printf(fails ? "%d failures\n" : "core tests ok\n", fails);
    return fails ? 1 : 0;
}
