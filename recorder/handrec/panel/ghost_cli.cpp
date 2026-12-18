// ghost_cli: the ghost's math without a headset, for cross-checking (ghost.py has the same math in Python).
//   ghost_cli [--head <x> <y> <z> <yaw_deg> <pitch_deg>] < script
// stdin: "<t> <panel line>" (seconds, then any line of the panel protocol: ghost-shapes <file>, ghost on, ghost R ...)
// and "@<t> dump"; '#' comments and blank lines are skipped. The head is fixed (default: the origin, looking along -Z,
// so the anchor is the identity and the eyes are at the origin). At each dump, one JSON line:
//   {"t":1.2,"L":[[x,y,z] x26] | null,"R":[...] | null}     (world joints, meters, null = hand not shown)
// Errors go to stderr and make the exit code 1. Host only: no OpenVR.
#include <cstdio>
#include <iostream>
#include <string>
#include <vector>

#include "ghost_core.h"

int main(int argc, char** argv) {
    ghost::HeadPose head = ghost::head_from_angles({}, 0, 0);
    if (argc == 7 && std::string(argv[1]) == "--head") {
        double v[5];
        for (int i = 0; i < 5; ++i)
            if (!ghost::to_number(argv[2 + i], v[i])) {
                std::fprintf(stderr, "ghost_cli: '%s' is not a number\n", argv[2 + i]);
                return 2;
            }
        head = ghost::head_from_angles({v[0], v[1], v[2]}, v[3] * ghost::kDeg, v[4] * ghost::kDeg);
    } else if (argc != 1) {
        std::fprintf(stderr, "usage: ghost_cli [--head x y z yaw_deg pitch_deg] < script\n");
        return 2;
    }
    ghost::Ghost g;
    g.max_dt = 1e9;   // a script may jump seconds between lines: the glide must still be exact
    std::vector<ghost::HandPacket> sink;
    double t_last = 0;
    int n = 0, errors = 0;
    std::string raw;
    while (std::getline(std::cin, raw)) {
        ++n;
        ghost::Timed tm;
        bool skip = false;
        std::string why;
        if (!ghost::parse_timed(raw, tm, skip, why)) {
            std::fprintf(stderr, "line %d: %s\n", n, why.c_str());
            ++errors;
            continue;
        }
        if (skip) continue;
        if (tm.t < t_last) {
            std::fprintf(stderr, "line %d: time %g goes back (was %g)\n", n, tm.t, t_last);
            ++errors;
            continue;
        }
        t_last = tm.t;
        sink.clear();
        g.tick(tm.t, &head, sink);   // everything up to this moment happens first
        if (tm.dump) {
            std::printf("{\"t\":%.9g", tm.t);
            for (int s = 0; s < 2; ++s) {
                ghost::Vec3 w[ghost::kJoints];
                std::printf(",\"%c\":", s == 0 ? 'L' : 'R');
                if (!g.world(s, w)) {
                    std::printf("null");
                    continue;
                }
                std::printf("[");
                for (int i = 0; i < ghost::kJoints; ++i)
                    std::printf("%s[%.9g,%.9g,%.9g]", i ? "," : "", w[i].x, w[i].y, w[i].z);
                std::printf("]");
            }
            std::printf("}\n");
        } else {
            for (const auto& l : g.command(tm.line)) {
                std::fprintf(stderr, "line %d: %s\n", n, l.c_str());
                if (l.rfind("error", 0) == 0) ++errors;
            }
            g.tick(tm.t, &head, sink);   // places the anchor on "ghost on" at this very time
        }
    }
    return errors ? 1 : 0;
}
