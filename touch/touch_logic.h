// touch_logic.h: the hand-touch state machine (see DESIGN.md). Header-only, no OpenVR, pure math + state.
//
// Space: any right-handed metric space (the driver uses SteamVR raw tracking space). Per frame the driver gives the
// index fingertip and the panel plane under it (from touchd); the Toucher says whether to take over the laser, where
// the laser goes, whether the index "click" is down, and what the scroll stick does.
//
// Plane convention: `normal` points out of the panel toward the user, `up` is the panel's +v direction in the plane.
// depth = dot(tip - point, normal): > 0 in front of the panel, < 0 behind (pressed in).
// Stick axes: x = right, y = up, as seen by the user looking at the panel:  right = cross(up, normal)
// (right-handed: right x up = normal; e.g. up (0,1,0), normal (0,0,1) -> right (1,0,0)).
// Stick sign (Params::scroll_natural, ONE bool): natural = content follows the finger. The finger moving down makes
// the content move down, so the view scrolls up: stick y > 0 (= "swipe up" gesture, which scrolls up). The finger
// moving right makes the stick x negative. With scroll_natural = false both signs flip (stick follows the finger).
#pragma once

#include <algorithm>
#include <cmath>
#include <cstdint>
#include <limits>

namespace touch {

struct Vec3 {
    float x = 0, y = 0, z = 0;
};
inline Vec3 operator+(Vec3 a, Vec3 b) { return {a.x + b.x, a.y + b.y, a.z + b.z}; }
inline Vec3 operator-(Vec3 a, Vec3 b) { return {a.x - b.x, a.y - b.y, a.z - b.z}; }
inline Vec3 operator*(Vec3 a, float k) { return {a.x * k, a.y * k, a.z * k}; }
inline float dot(Vec3 a, Vec3 b) { return a.x * b.x + a.y * b.y + a.z * b.z; }
inline Vec3 cross(Vec3 a, Vec3 b) { return {a.y * b.z - a.z * b.y, a.z * b.x - a.x * b.z, a.x * b.y - a.y * b.x}; }
inline float length(Vec3 a) { return std::sqrt(dot(a, a)); }
inline Vec3 normalized(Vec3 a) {
    const float l = length(a);
    return l > 1e-9f ? a * (1.0f / l) : Vec3{};
}
inline bool finite(Vec3 a) { return std::isfinite(a.x) && std::isfinite(a.y) && std::isfinite(a.z); }

enum class State : uint32_t {
    Off,      // touch disabled for this hand
    Idle,     // nothing near
    Hover,    // fingertip in front of a panel, laser follows it
    Contact,  // pressed in; laser frozen at p0. Also the state during a tap's click.
    Scroll,   // dragging in the plane: stick = finger velocity, no click
    Hold,     // still for hold_s: click down, laser follows the finger (drag)
    Fling,    // after a scroll release: the stick still decays; the laser is only overridden while hovering
};

struct Params {
    float hover_m = 0.06f;        // hover zone: 0..hover_m in front of the panel
    float press_m = -0.004f;      // Hover -> Contact when depth < press_m
    float release_m = 0.010f;     // leave Contact/Scroll/Hold when depth > release_m (hysteresis)
    float slop_m = 0.012f;        // in-plane movement before Contact becomes Scroll
    float hold_s = 0.5f;          // still this long in Contact: Hold (click down)
    float tap_max_s = 0.4f;       // release within this long (and no Scroll): a tap. (0.4..0.5 s: neither, no click)
    float click_s = 0.06f;        // tap click duration
    float scroll_gain = 6.0f;     // stick per m/s of finger velocity in the plane
    bool scroll_natural = true;   // content follows the finger (see top)
    float fling_tau_s = 0.35f;    // stick decay after a scroll release
    float plane_max_age_s = 0.2f; // older plane = invalid
    float laser_back_m = 0.08f;   // laser origin this far in front of the target
    float extended_min_ratio = 0.85f;  // index_extended(): straightness (chord / bone sum) needed
    // Extras (not tuned from driver.txt):
    float hover_exit_m = 0.07f;   // leave Hover above this (hysteresis over hover_m)
    float behind_max_m = 0.05f;   // entering Contact needs depth >= -behind_max_m (finger came through, not from behind)
    float vel_tau_s = 0.03f;      // low-pass of the in-plane finger velocity
    float stick_deadzone = 0.02f; // stick values below this are sent as 0
    float fling_end = 0.03f;      // fling ends when both stick axes fall below this
};

struct Input {
    double t = 0;                 // pose time, seconds (same clock as plane_t)
    bool enabled = true;          // false: State::Off
    bool tracked = false;
    bool extended = false;        // index finger straight (index_extended)
    Vec3 tip;                     // index fingertip
    bool plane_valid = false;
    Vec3 plane_point, plane_normal, plane_up;
    double plane_t = 0;           // when the plane was measured
    uint32_t panel_id = 0;        // touchd's overlay index; a change during Contact/Scroll/Hold releases (no click)
};

struct Output {
    State state = State::Off;
    bool engaged = false;         // override the laser with laser_origin/laser_dir
    Vec3 laser_origin, laser_dir; // dir = -normal (into the panel)
    bool click = false;           // index pinch click
    float stick_x = 0, stick_y = 0;
    bool stick_active = false;    // override the swipe stick with stick_x/y
    float depth = std::numeric_limits<float>::quiet_NaN();  // signed distance in front of the plane
};

// Finger straightness: chord from the proximal joint to the tip over the bone-length sum (1 = straight), and the
// finger must point away from the wrist.
inline bool index_extended(Vec3 tip, Vec3 distal, Vec3 intermediate, Vec3 proximal, Vec3 wrist, float min_ratio = 0.85f) {
    const float bones = length(tip - distal) + length(distal - intermediate) + length(intermediate - proximal);
    if (bones < 1e-4f) return false;
    const float ratio = length(tip - proximal) / bones;
    return ratio > min_ratio && dot(tip - proximal, proximal - wrist) > 0.0f;
}

class Toucher {
public:
    Params p;

    Output update(const Input& in) {
        Output o;
        const float nan = std::numeric_limits<float>::quiet_NaN();
        o.depth = nan;
        if (!in.enabled) {
            lose();
            have_prev_ = false;
            o.state = State::Off;
            return o;
        }
        // A clock that is not a number, or that went backwards, voids everything pending (timers would otherwise run
        // negative: a click held until the clock catches up; a NaN in the fling decay never ends).
        if (!std::isfinite(in.t) || (have_prev_ && in.t < prev_t_)) {
            lose();
            have_prev_ = false;
            have_plane_ = false;
            if (std::isfinite(in.t)) prev_t_ = in.t;
            o.state = State::Idle;
            return o;
        }
        const double raw_dt = have_prev_ ? in.t - prev_t_ : 0.0;
        const bool gap = raw_dt > kMaxDt;  // a stall: the finger's velocity over it means nothing
        float dt = float(std::clamp(raw_dt, 0.0, kMaxDt));
        prev_t_ = in.t;
        if (!in.tracked || !finite(in.tip)) {
            have_plane_ = false;
            lose();
            have_prev_ = false;
            o.state = State::Idle;
            return o;
        }
        // Plane basis.
        const Vec3 n = normalized(in.plane_normal);
        Vec3 u = in.plane_up - n * dot(in.plane_up, n);
        u = normalized(u);
        const bool plane_ok = in.plane_valid && finite(in.plane_point) && length(n) > 0.5f && length(u) > 0.5f &&
                              (in.t - in.plane_t) <= p.plane_max_age_s;
        const Vec3 r = cross(u, n);  // right
        float depth = 0;
        Vec3 proj{};
        if (plane_ok) {
            depth = dot(in.tip - in.plane_point, n);
            proj = in.tip - n * depth;
            o.depth = depth;
        }
        // The plane turned around (normal flipped) or another panel took over: depth means something else now. Pending
        // contact is released (no click) and a new press needs a fresh approach (else a flip from +30 mm to -30 mm
        // would "press").
        bool plane_changed = false;
        if (plane_ok) {
            plane_changed = have_plane_ && (in.panel_id != last_panel_ || dot(n, prev_n_) < 0.5f);
            prev_n_ = n;
            last_panel_ = in.panel_id;
            have_plane_ = true;
        } else {
            have_plane_ = false;
        }
        // In-plane velocity of the finger (low-passed); primed from the second frame of a contact.
        if (gap) {
            vel_x_ = vel_y_ = 0;
        } else if (have_prev_ && dt > 1e-4f) {
            const Vec3 d = in.tip - prev_tip_;
            const float vx = dot(d, r) / dt, vy = dot(d, u) / dt;
            const float a = 1.0f - std::exp(-dt / std::max(p.vel_tau_s, 1e-4f));
            vel_x_ += a * (vx - vel_x_);
            vel_y_ += a * (vy - vel_y_);
        }
        prev_tip_ = in.tip;
        have_prev_ = true;

        auto laser_at = [&](Vec3 target) {
            o.engaged = true;
            o.laser_origin = target + n * p.laser_back_m;
            o.laser_dir = n * -1.0f;
        };
        auto compute_stick = [&]() {
            const float s = p.scroll_natural ? -p.scroll_gain : p.scroll_gain;
            stick_x_ = std::clamp(vel_x_ * s, -1.0f, 1.0f);
            stick_y_ = std::clamp(vel_y_ * s, -1.0f, 1.0f);
        };
        auto put_stick = [&]() {
            o.stick_active = true;
            o.stick_x = std::fabs(stick_x_) < p.stick_deadzone ? 0.0f : stick_x_;
            o.stick_y = std::fabs(stick_y_) < p.stick_deadzone ? 0.0f : stick_y_;
        };

        // A tap's click is under way: it can't be cancelled by anything but a loss.
        if (tap_active_) {
            if (!plane_ok) {
                lose();
                o.state = State::Idle;
                return o;
            }
            if (in.t - tap_t0_ < p.click_s) {
                o.state = State::Contact;
                o.click = true;
                laser_at(p0_);
                return o;
            }
            tap_active_ = false;
            // Hover, also when the finger is already pressing again (a quick second tap): then Contact starts below.
            const bool near = in.extended && depth >= -p.behind_max_m && depth < p.hover_m;
            state_ = near ? State::Hover : State::Idle;
        }

        if (!plane_ok) {
            if (state_ == State::Fling) {  // the finger left: let the stick run out
                decay_fling(dt);
                if (state_ == State::Fling) {
                    o.state = State::Fling;
                    put_stick();
                    return o;
                }
            }
            lose();
            o.state = State::Idle;
            return o;
        }
        if (plane_changed) {
            if (state_ == State::Contact || state_ == State::Scroll || state_ == State::Hold) lose();  // no click
            armed_ = false;
            if (state_ == State::Hover) state_ = State::Idle;
        }
        if ((state_ == State::Contact || state_ == State::Scroll || state_ == State::Hold) && in.panel_id != panel_id_) {
            lose();  // slid onto another panel: release, no click
            state_ = State::Idle;
        }

        switch (state_) {
            case State::Off:
            case State::Idle:
            case State::Hover:
            case State::Fling: {
                const bool front = in.extended && depth >= -p.behind_max_m &&
                                   depth < (state_ == State::Hover ? p.hover_exit_m : p.hover_m);
                const bool hovering = front && depth >= p.press_m;
                // Contact needs an approach through the hover zone (a finger already behind the panel stays idle).
                if (front && depth < p.press_m && (state_ == State::Hover || armed_)) {
                    state_ = State::Contact;
                    armed_ = false;
                    p0_ = proj;
                    t0_ = in.t;
                    panel_id_ = in.panel_id;
                    vel_x_ = vel_y_ = 0;
                    stick_x_ = stick_y_ = 0;
                    o.state = State::Contact;
                    laser_at(p0_);
                    return o;
                }
                armed_ = hovering;
                if (state_ == State::Hover && !hovering) state_ = State::Idle;
                if (state_ == State::Fling) {
                    decay_fling(dt);
                    if (state_ == State::Fling) {
                        o.state = State::Fling;
                        put_stick();
                        if (hovering) laser_at(proj);
                        return o;
                    }
                }
                state_ = hovering ? State::Hover : State::Idle;
                if (hovering) laser_at(proj);
                o.state = state_;
                return o;
            }
            case State::Contact: {
                if (depth > p.release_m) {
                    if (in.t - t0_ <= p.tap_max_s) {  // tap: click at p0 for click_s
                        tap_active_ = true;
                        tap_t0_ = in.t;
                        o.state = State::Contact;
                        o.click = true;
                        laser_at(p0_);
                        return o;
                    }
                    return released(in, depth, proj, n, o);
                }
                compute_stick();
                if (length(proj - p0_) > p.slop_m) {
                    state_ = State::Scroll;
                    o.state = State::Scroll;
                    laser_at(p0_);
                    put_stick();
                    return o;
                }
                if (in.t - t0_ >= p.hold_s) {
                    state_ = State::Hold;
                    o.state = State::Hold;
                    o.click = true;
                    laser_at(p0_);  // the click goes down where the finger touched; the drag follows from the next frame
                    return o;
                }
                o.state = State::Contact;
                laser_at(p0_);
                return o;
            }
            case State::Scroll: {
                compute_stick();
                if (depth > p.release_m) {
                    if (std::fabs(stick_x_) >= p.fling_end || std::fabs(stick_y_) >= p.fling_end) {
                        state_ = State::Fling;
                        const bool hovering = hover_zone(in, depth);
                        armed_ = hovering;
                        o.state = State::Fling;
                        put_stick();
                        if (hovering) laser_at(proj);
                        return o;
                    }
                    return released(in, depth, proj, n, o);
                }
                o.state = State::Scroll;
                laser_at(p0_);
                put_stick();
                return o;
            }
            case State::Hold: {
                if (depth > p.release_m) return released(in, depth, proj, n, o);
                o.state = State::Hold;
                o.click = true;
                laser_at(proj);
                return o;
            }
        }
        return o;
    }

    State state() const { return state_; }

private:
    bool hover_zone(const Input& in, float depth) const {
        return in.extended && depth >= p.press_m && depth < p.hover_m;
    }
    // Back to Hover or Idle after a non-tap release.
    Output released(const Input& in, float depth, Vec3 proj, Vec3 n, Output o) {
        stick_x_ = stick_y_ = 0;
        const bool hovering = hover_zone(in, depth);
        armed_ = hovering;
        state_ = hovering ? State::Hover : State::Idle;
        o.state = state_;
        o.click = false;
        o.stick_active = false;
        if (hovering) {
            o.engaged = true;
            o.laser_origin = proj + n * p.laser_back_m;
            o.laser_dir = n * -1.0f;
        }
        return o;
    }
    void decay_fling(float dt) {
        const float k = std::exp(-dt / std::max(p.fling_tau_s, 1e-3f));
        stick_x_ *= k;
        stick_y_ *= k;
        if (std::fabs(stick_x_) < p.fling_end && std::fabs(stick_y_) < p.fling_end) {
            stick_x_ = stick_y_ = 0;
            state_ = State::Idle;
        }
    }
    // Release everything, no click.
    void lose() {
        state_ = State::Idle;
        tap_active_ = false;
        armed_ = false;
        vel_x_ = vel_y_ = stick_x_ = stick_y_ = 0;
    }

    static constexpr double kMaxDt = 0.1;
    State state_ = State::Idle;
    bool have_plane_ = false;
    uint32_t last_panel_ = 0;
    Vec3 prev_n_;
    bool tap_active_ = false, armed_ = false, have_prev_ = false;
    double t0_ = 0, tap_t0_ = 0, prev_t_ = 0;
    uint32_t panel_id_ = 0;
    Vec3 p0_, prev_tip_;
    float vel_x_ = 0, vel_y_ = 0, stick_x_ = 0, stick_y_ = 0;
};

}  // namespace touch
