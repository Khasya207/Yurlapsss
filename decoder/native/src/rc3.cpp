#include "yurlaps_decoder/rc3.hpp"

#include <algorithm>
#include <array>
#include <bit>
#include <cstddef>
#include <cstdint>

namespace yurlaps::decoder {
namespace {

// Tail-biting is not used here: eight zero bits close the trellis. `history`
// holds the input bits with the newest in bit 0, so the 24 bit shift register
// the generator sees has the previous input in bit 1.
constexpr std::uint64_t PARITY_MASK = 0xeec20cu;
constexpr std::uint64_t REGISTER_MASK = 0xffffffu;

// Widened until random noise still never survived the zero tail check while
// up to six corrupted channel symbols per frame decode correctly. A beam step
// costs a few microseconds, and it only runs after the strict decoder failed.
constexpr int BEAM_PATHS = 128;
constexpr int BEAM_MAX_DISTANCE = 6;

// The two generators (0xeec20f / 0xeec20d) differ in a single bit, so only one
// parity has to be computed: the second output is the first one xored with the
// difference bit.
int first_parity(std::uint64_t reg) {
    return std::popcount(reg & (PARITY_MASK | 3u)) & 1;
}
int second_parity(std::uint64_t reg) {
    return std::popcount(reg & (PARITY_MASK | 1u)) & 1;
}

struct Path {
    std::uint64_t history{};  // input bits, newest in bit 0
    int last{};               // differential encoder reference symbol
    int mismatch{};
    int metric{};
};

std::array<bool, RC3_INPUT_BITS> message_bits(std::uint32_t id, std::uint8_t status) {
    std::uint32_t message = 0;
    for (std::size_t index = 0; index < RC3_MESSAGE_BITS; ++index) {
        std::uint32_t bit = 0;
        if (index % 4 == 0) {
            bit = (status >> (7 - index / 4)) & 1u;
        } else {
            const std::size_t position = index - 1 - index / 4;
            bit = (id >> (23 - position)) & 1u;
        }
        message |= bit << index;
    }
    std::array<bool, RC3_INPUT_BITS> bits{};
    for (std::size_t index = 0; index < RC3_MESSAGE_BITS; ++index) {
        bits[index] = ((message >> (RC3_MESSAGE_BITS - 1 - index)) & 1u) != 0u;
    }
    return bits;
}

}  // namespace

Rc3Message split_rc3_message(std::uint32_t message) {
    Rc3Message out;
    for (std::size_t index = 0; index < RC3_MESSAGE_BITS; ++index) {
        const std::uint32_t bit = (message >> index) & 1u;
        if (index % 4 == 0) {
            out.status = static_cast<std::uint8_t>((out.status << 1u) | bit);
        } else {
            out.id = (out.id << 1u) | bit;
        }
    }
    return out;
}

std::array<std::uint8_t, RC3_PAYLOAD_SYMBOLS> encode_rc3(std::uint32_t id,
                                                         std::uint8_t status) {
    const auto bits = message_bits(id & RC3_MAX_ID, status);

    // The two generator polynomials differ in one bit, so the pair is computed
    // as one parity plus the difference and then differentially chained: the
    // second symbol of a pair is the previous symbol xor the bit that entered
    // the register two steps earlier.
    std::array<std::uint8_t, RC3_PAYLOAD_SYMBOLS> symbols{};
    std::uint64_t history = 0;
    int last = 0;
    for (std::size_t step = 0; step < RC3_INPUT_BITS; ++step) {
        history = (history << 1u) | static_cast<std::uint64_t>(bits[step] ? 1u : 0u);
        const auto reg = history & REGISTER_MASK;
        const int first = last ^ first_parity(reg);
        const int second = first ^ second_parity(reg);
        symbols[step * 2] = static_cast<std::uint8_t>(first);
        symbols[step * 2 + 1] = static_cast<std::uint8_t>(second);
        last = second;
    }
    return symbols;
}

std::array<std::uint8_t, RC3_FRAME_SYMBOLS> encode_rc3_frame(std::uint32_t id,
                                                             std::uint8_t status) {
    std::array<std::uint8_t, RC3_FRAME_SYMBOLS> frame{};
    // Init: four constant-phase symbols, which the differential chain turns
    // into one change followed by three holds.
    std::size_t at = 0;
    for (std::size_t symbol = 0; symbol < RC3_INIT_SYMBOLS; ++symbol) frame[at++] = 1;
    for (std::size_t symbol = 0; symbol < RC3_PREAMBLE_SYMBOLS; ++symbol) {
        frame[at++] = static_cast<std::uint8_t>(
            (RC3_PREAMBLE >> (RC3_PREAMBLE_SYMBOLS - 1 - symbol)) & 1u);
    }
    const auto payload = encode_rc3(id, status);
    for (const auto symbol : payload) {
        frame[at++] = static_cast<std::uint8_t>(symbol != 0u ? 1u : 0u);
    }
    // The trailing symbols are free-form; holding the phase is enough.
    while (at < frame.size()) frame[at++] = 0;
    return frame;
}

std::optional<Rc3Message> decode_rc3(
    const std::array<std::uint8_t, RC3_PAYLOAD_SYMBOLS>& softbits) {
    // Fast path: every codeword satisfies b0 ^ b1 == previous input bit, and
    // the eight tail bits must be zero. Anything violating that is not worth
    // the beam search.
    {
        std::uint64_t reg = 0;
        int previous_symbol = 0;
        bool valid = true;
        for (std::size_t index = 0; index < RC3_PAYLOAD_SYMBOLS; index += 2) {
            const int parity = std::popcount(reg & PARITY_MASK) & 1;
            const int first_symbol = softbits[index] > 127 ? 1 : 0;
            const int second_symbol = softbits[index + 1] > 127 ? 1 : 0;
            const int first = first_symbol ^ previous_symbol;
            const int second = second_symbol ^ first_symbol;
            previous_symbol = second_symbol;
            const int redundant = static_cast<int>((reg >> 1) & 1u);
            if ((first ^ second) != redundant) {
                valid = false;
                break;
            }
            reg |= static_cast<std::uint64_t>(parity ^ second);
            reg <<= 1u;
        }
        if (valid) {
            reg >>= 1u;
            if ((reg & 0xffu) == 0u) {
                const auto message = static_cast<std::uint32_t>((reg >> 8u) & 0xffffffffu);
                auto out = split_rc3_message(message);
                if (out.id != 0u) return out;
            }
        }
    }

    // Soft path: keep the best few paths, pruned by hard symbol distance.
    std::array<int, RC3_PAYLOAD_SYMBOLS> hard{};
    std::array<int, RC3_PAYLOAD_SYMBOLS> weight{};
    for (std::size_t index = 0; index < RC3_PAYLOAD_SYMBOLS; ++index) {
        const int value = static_cast<int>(softbits[index]) - 128;
        hard[index] = value >= 0 ? 1 : 0;
        weight[index] = value;
    }

    std::array<Path, 2 * BEAM_PATHS> paths{};
    std::array<Path, 2 * BEAM_PATHS> next{};
    int path_count = 1;
    paths[0] = {};

    for (std::size_t step = 0; step < RC3_INPUT_BITS; ++step) {
        const int branches = step < RC3_MESSAGE_BITS ? 2 : 1;
        int next_count = 0;
        for (int index = 0; index < path_count; ++index) {
            const Path& path = paths[static_cast<std::size_t>(index)];
            for (int branch = 0; branch < branches; ++branch) {
                const auto history = (path.history << 1u) | static_cast<std::uint64_t>(branch);
                const auto reg = history & REGISTER_MASK;
                const int first = path.last ^ first_parity(reg);
                const int second = first ^ second_parity(reg);

                const std::size_t at = step * 2;
                const int mismatch = path.mismatch
                    + (first != hard[at]) + (second != hard[at + 1]);
                if (mismatch > BEAM_MAX_DISTANCE) continue;
                const int metric = path.metric
                    + (first != 0 ? weight[at] : -weight[at])
                    + (second != 0 ? weight[at + 1] : -weight[at + 1]);
                next[static_cast<std::size_t>(next_count++)] = {history, second, mismatch, metric};
            }
        }
        if (next_count == 0) return std::nullopt;
        if (next_count > BEAM_PATHS) {
            std::nth_element(next.begin(), next.begin() + BEAM_PATHS,
                             next.begin() + next_count,
                             [](const Path& left, const Path& right) {
                                 return left.metric > right.metric;
                             });
            next_count = BEAM_PATHS;
        }
        std::copy_n(next.begin(), next_count, paths.begin());
        path_count = next_count;
    }

    const auto best = std::max_element(paths.begin(), paths.begin() + path_count,
        [](const Path& left, const Path& right) { return left.metric < right.metric; });
    if (best == paths.begin() + path_count) return std::nullopt;
    auto out = split_rc3_message(static_cast<std::uint32_t>(best->history >> 8u));
    if (out.id == 0u) return std::nullopt;
    return out;
}

bool AmbBlacklist::accept(std::uint64_t timestamp_us, std::uint32_t id, std::uint8_t status) {
    const bool status_message = (status & 0xf8u) == 0xf8u;
    const bool counter_set = (status & 0x07u) != 0u;
    // Ordinary frames, and the older AMBrc transponders that set every status
    // bit, are always reported unless a status message condemned them.
    if (!status_message || !counter_set) return (status & 0x07u) == 0u;

    const auto top = static_cast<std::uint8_t>(id >> 16u);
    if (status != 0xffu) {
        last_status_us_[top] = timestamp_us;
        return false;
    }
    if (banned(id)) return false;
    const auto found = last_status_us_.find(top);
    if (found != last_status_us_.end() && timestamp_us <= found->second + WINDOW_US) {
        banned_.insert(id);
        return false;
    }
    return true;
}

}  // namespace yurlaps::decoder
