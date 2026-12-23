// The arena's C rules as a small library, for the browser (WebAssembly) and for the
// server. The rules come from the arena's own `arena.h`; this file adds no rules.
//
// The server plays each run again and compares it with the browser, digit for digit.
// The system's sinf, cosf and atan2f do not give the same last digit in the two, so
// they are made here from + - * / alone, which do.
#include <math.h>
#include <stdint.h>

namespace same
{
    const double PI = 3.14159265358979323846;

    // For an angle in [-PI/4, PI/4].
    inline double SinPart(double r)
    {
        const double s = r * r;
        return r * (1 - s / 6 * (1 - s / 20 * (1 - s / 42 * (1 - s / 72 * (1 - s / 110 * (1 - s / 156 * (1 - s / 210)))))));
    }
    inline double CosPart(double r)
    {
        const double s = r * r;
        return 1 - s / 2 * (1 - s / 12 * (1 - s / 30 * (1 - s / 56 * (1 - s / 90 * (1 - s / 132 * (1 - s / 182 * (1 - s / 240)))))));
    }
    // sin(x + quarters * PI / 2)
    inline float Wave(float x, int quarters)
    {
        const double turns = floor((double)x * (2 / PI) + 0.5);
        const double r = ((double)x - turns * 1.57079632679489655800) - turns * 6.12323399573676603587e-17;
        const int quadrant = ((int)((long long)turns & 3) + quarters) & 3;
        const double value = quadrant & 1 ? CosPart(r) : SinPart(r);
        return (float)(quadrant & 2 ? -value : value);
    }
    inline float Sin(float x) { return Wave(x, 0); }
    inline float Cos(float x) { return Wave(x, 1); }
    inline float Atan2(float y, float x)
    {
        const double b = fabs((double)y), a = fabs((double)x);
        const double high = a > b ? a : b, low = a > b ? b : a;
        double angle = 0;
        if (high > 0)
        {
            const double share = low / high;
            // Bring the share near to 0, where the series below is exact enough.
            const bool is_far = share > 0.4142135623730950;
            const double t = is_far ? (share - 1) / (share + 1) : share;
            double sum = 0;
            for (int k = 45; k >= 1; k -= 2)
                sum = (k % 4 == 1 ? 1.0 : -1.0) / k + t * t * sum;
            angle = sum * t + (is_far ? PI / 4 : 0);
        }
        if (b > a)
            angle = PI / 2 - angle;
        if (signbit(x))
            angle = PI - angle;
        return (float)(signbit(y) ? -angle : angle);
    }
}
#define sinf same::Sin
#define cosf same::Cos
#define atan2f same::Atan2
#include "arena.h"

using namespace arena;

struct Setup
{
    const float *floor, *meta;
    const int8_t *flow;
    int32_t rows, columns, players, soldiers, mode;
    float max_seconds;
};
static World WorldFor(const Setup *s, float *state)
{
    return MakeWorld(state, s->floor, s->meta, s->rows, s->columns, s->players, s->soldiers, s->max_seconds, 1, s->mode);
}

extern "C"
{
    int arena_state_dim(int players, int mode) { return StateDim(players, mode); }
    int arena_obs_dim(int players, int mode) { return ObsDim(players, mode); }
    int arena_meta_dim(int mode) { return MetaDim(mode); }
    void arena_start(const Setup *s, float *state) { RoundStart(WorldFor(s, state)); }
    // One tick of the rules: `commands` is [players][7]. Returns the team that won, or -1.
    int arena_step(const Setup *s, float *state, const float *commands)
    {
        return Advance(WorldFor(s, state), commands, true);
    }
    void arena_observe(const Setup *s, float *state, float *obs)
    {
        for (int p = 0; p < s->players; ++p)
            Observe(WorldFor(s, state), p, obs + p * ObsDim(s->players, s->mode));
    }
    void arena_script(const Setup *s, float *state, float *commands)
    {
        for (int p = 0; p < s->players; ++p)
            ScriptOne(WorldFor(s, state), s->flow, p, commands + p * HEADS);
    }
    float arena_math(int which, float a, float b)
    {
        return which == 0 ? sinf(a) : which == 1 ? cosf(a) : atan2f(a, b);
    }
}
