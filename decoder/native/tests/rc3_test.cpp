#include "yurlaps_decoder/rc3.hpp"

#include <array>
#include <cstdint>
#include <cstdio>
#include <random>

using namespace yurlaps::decoder;

namespace {

int failures = 0;

void check(bool condition, const char* what) {
    if (!condition) {
        std::printf("FAIL: %s\n", what);
        ++failures;
    }
}

std::array<std::uint8_t, RC3_PAYLOAD_SYMBOLS> soft_payload(
    const std::array<std::uint8_t, RC3_FRAME_SYMBOLS>& frame) {
    std::array<std::uint8_t, RC3_PAYLOAD_SYMBOLS> soft{};
    for (std::size_t index = 0; index < soft.size(); ++index) {
        soft[index] = frame[RC3_INIT_SYMBOLS + RC3_PREAMBLE_SYMBOLS + index] ? 255 : 0;
    }
    return soft;
}

void round_trip() {
    const std::uint32_t ids[] = {1u, 2504260u, 9999999u, 0x00ffffffu};
    const std::uint8_t statuses[] = {0x00, 0x05, 0xf8, 0xff};
    for (const auto id : ids) {
        for (const auto status : statuses) {
            const auto frame = encode_rc3_frame(id, status);
            check(frame.size() == 104, "frame length");
            check(frame[0] == 1, "init is constant phase");
            for (std::size_t index = 0; index < RC3_PREAMBLE_SYMBOLS; ++index) {
                check(frame[RC3_INIT_SYMBOLS + index]
                        == ((RC3_PREAMBLE >> (15 - index)) & 1u), "preamble bits");
            }
            check(frame.back() == 0, "tail holds the phase");

            const auto decoded = decode_rc3(soft_payload(frame));
            check(decoded.has_value(), "round trip decodes");
            if (decoded) {
                check(decoded->id == id, "round trip id");
                check(decoded->status == status, "round trip status");
            }
        }
    }
}

void corrects_symbol_errors() {
    std::mt19937 rng(7);
    long corrected = 0;
    constexpr int trials = 200;
    for (int trial = 0; trial < trials; ++trial) {
        const auto frame = encode_rc3_frame(2504260u, 0x00);
        auto soft = soft_payload(frame);
        soft[std::uniform_int_distribution<std::size_t>(0, soft.size() - 1)(rng)] ^= 0xff;
        const auto decoded = decode_rc3(soft);
        if (decoded && decoded->id == 2504260u) ++corrected;
    }
    check(corrected == trials, "one symbol error is always corrected");
}

void rejects_noise() {
    std::mt19937 rng(11);
    long accepted = 0;
    constexpr int trials = 5000;
    for (int trial = 0; trial < trials; ++trial) {
        std::array<std::uint8_t, RC3_PAYLOAD_SYMBOLS> soft{};
        for (auto& value : soft) value = static_cast<std::uint8_t>(rng() & 0xff);
        if (decode_rc3(soft)) ++accepted;
    }
    check(accepted * 100 <= trials, "noise is mostly rejected");
}

void blacklist() {
    AmbBlacklist list;
    const std::uint32_t id = 0x00123456u;
    const std::uint32_t other = 0x00abcdefu;

    check(list.accept(1'000, id, 0x00), "ordinary frame accepted");
    check(list.accept(2'000, id, 0x08), "counter-free frame accepted");
    check(!list.accept(3'000, id, 0xf9), "status frame is not a passing");

    // A status frame now marks the id's top byte, so a following all-ones frame
    // within the window is treated as another status message.
    check(!list.accept(4'000, id, 0xff), "all-ones frame after status is dropped");
    check(list.banned(id), "id is banned");
    check(!list.accept(500'000, id, 0xff), "ban outlives the window");
    check(list.accept(500'000, other, 0xff), "other top byte is unaffected");
    check(list.accept(500'000, id, 0x00), "ordinary frames stay accepted");
}

}  // namespace

int main() {
    round_trip();
    corrects_symbol_errors();
    rejects_noise();
    blacklist();
    if (failures != 0) {
        std::printf("%d checks failed\n", failures);
        return 1;
    }
    std::printf("rc3 tests passed\n");
    return 0;
}
