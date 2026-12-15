#include "panel_core.h"
#include <cassert>
#include <cmath>
#include <cstdio>

static bool near(float a, float b) { return std::fabs(a - b) < 1e-4f; }

int main() {
    using namespace handrec;
    // Head at (1, 1.6, 2) looking along world -Z (identity rotation).
    float head[3][4] = {{1, 0, 0, 1}, {0, 1, 0, 1.6f}, {0, 0, 1, 2}};
    float m[3][4];
    place_card(head, 1.3f, 0.1f, m);
    assert(near(m[0][3], 1) && near(m[1][3], 1.7f) && near(m[2][3], 0.7f));
    assert(near(m[0][0], 1) && near(m[2][2], 1));                 // faces +Z, back at the head
    // Head turned 90 degrees left (looking along world -X): the card is at -X and its +Z points to +X.
    float left[3][4] = {{0, 0, 1, 0}, {0, 1, 0, 1.5f}, {-1, 0, 0, 0}};
    place_card(left, 1.0f, 0.f, m);
    assert(near(m[0][3], -1) && near(m[2][3], 0));
    assert(near(m[0][2], 1) && near(m[2][2], 0));                  // local +Z -> world +X
    // Looking straight down still gives a level card in front.
    float down[3][4] = {{1, 0, 0, 0}, {0, 0, 1, 1.5f}, {0, -1, 0, 0}};
    place_card(down, 1.0f, 0.f, m);
    assert(near(m[1][0], 0) && near(m[1][1], 1) && near(m[1][2], 0));
    assert(top_y(790.f, 800) == 10 && top_y(0.f, 800) == 800);
    Command c = parse("  card /dev/shm/a b.png \n");
    assert(c.verb == "card" && c.arg == "/dev/shm/a b.png");
    assert(parse("quit").verb == "quit" && parse("quit").arg.empty());
    assert(parse("   ").verb.empty());
    {   // a card placed in front is at 0-5 degrees; turned away 90; behind 180
        float head[3][4] = {{1, 0, 0, 0}, {0, 1, 0, 1.6f}, {0, 0, 1, 0}};
        float card[3][4];
        place_card(head, 1.3f, 0.08f, card);
        const float p[3] = {card[0][3], card[1][3], card[2][3]};
        assert(view_angle(head, p) < 5.f);
        const float side[3] = {1.f, 1.6f, 0.f}, back[3] = {0.f, 1.6f, 1.f};
        assert(std::fabs(view_angle(head, side) - 90.f) < 0.1f && view_angle(head, back) > 179.f);
    }
    std::puts("panel_core: all checks passed");
    return 0;
}
