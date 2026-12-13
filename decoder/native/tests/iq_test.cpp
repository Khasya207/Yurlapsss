#include "yurlaps_decoder/iq.hpp"
#include "yurlaps_decoder/rc3.hpp"
#include "yurlaps_decoder/yurlaps.hpp"

#include <complex>
#include <cstdint>
#include <cstdio>
#include <vector>

using namespace yurlaps::decoder;

namespace {

int failures = 0;

void check(bool condition, const char* what) {
    if (!condition) {
        std::printf("FAIL: %s\n", what);
        ++failures;
    }
}

void append_symbol(std::vector<IqSample>& samples, float sign, float phase) {
    const auto value = std::polar(0.8f, phase) * sign;
    samples.push_back({value.real(), value.imag()});
    samples.push_back({value.real(), value.imag()});
}

void append_yurlaps(std::vector<IqSample>& samples, std::uint32_t id, float phase) {
    const auto payload = encode_yurlaps(id);
    for (int symbol = 0; symbol < 4; ++symbol) append_symbol(samples, -1.0f, phase);
    for (int symbol = 0; symbol < 16; ++symbol) {
        append_symbol(samples, (YURLAPS_PREAMBLE & (1u << (15 - symbol))) ? 1.0f : -1.0f, phase);
    }
    for (const auto bit : payload) append_symbol(samples, bit > 127u ? 1.0f : -1.0f, phase);
    for (int symbol = 0; symbol < 4; ++symbol) {
        append_symbol(samples, (YURLAPS_TAIL_PATTERN & (1u << (3 - symbol))) ? 1.0f : -1.0f, phase);
    }
    samples.insert(samples.end(), 100, {0.0f, 0.0f});
}

void append_rc3(std::vector<IqSample>& samples, std::uint32_t id, std::uint8_t status, float phase,
                float polarity = 1.0f) {
    const auto frame = encode_rc3_frame(id, status);
    for (const auto symbol : frame) {
        append_symbol(samples, (symbol != 0u ? -1.0f : 1.0f) * polarity, phase);
    }
    samples.insert(samples.end(), 100, {0.0f, 0.0f});
}

std::vector<IqPassing> decode(const std::vector<IqSample>& samples) {
    IqDecoder decoder;
    std::vector<IqPassing> passings;
    decoder.set_callback([&passings](const IqPassing& passing) { passings.push_back(passing); });
    decoder.feed(samples);
    decoder.flush();
    return passings;
}

void yurlaps_still_decodes() {
    std::vector<IqSample> samples;
    for (int repeat = 0; repeat < 3; ++repeat) append_yurlaps(samples, 2504260u, 0.71f);
    const auto passings = decode(samples);
    check(passings.size() == 1, "one yurlaps passing");
    if (!passings.empty()) {
        check(passings.front().id == 2504260u, "yurlaps id");
        check(passings.front().hits == 3u, "yurlaps hit count");
        check(passings.front().mer_db > 20.0f, "yurlaps mer");
    }
}

void rc3_decodes() {
    std::vector<IqSample> samples;
    for (int repeat = 0; repeat < 3; ++repeat) append_rc3(samples, 2504261u, 0x00, -1.1f);
    const auto passings = decode(samples);
    check(passings.size() == 1, "one rc3 passing");
    if (!passings.empty()) {
        check(passings.front().id == 2504261u, "rc3 id");
        check(passings.front().hits == 3u, "rc3 hit count");
    }
}

void mixed_protocols() {
    std::vector<IqSample> samples;
    for (int repeat = 0; repeat < 2; ++repeat) append_yurlaps(samples, 2504260u, 0.3f);
    for (int repeat = 0; repeat < 2; ++repeat) append_rc3(samples, 111111u, 0x00, -0.5f);
    for (int repeat = 0; repeat < 2; ++repeat) append_yurlaps(samples, 2504260u, 1.4f);
    const auto passings = decode(samples);
    check(passings.size() == 2, "both protocols produce a passing");

    bool saw_yurlaps = false;
    bool saw_rc3 = false;
    for (const auto& passing : passings) {
        if (passing.id == 2504260u) saw_yurlaps = true;
        if (passing.id == 111111u) saw_rc3 = true;
    }
    check(saw_yurlaps, "yurlaps id in mixed stream");
    check(saw_rc3, "rc3 id in mixed stream");
}

void rc3_status_frames_are_not_ids() {
    std::vector<IqSample> samples;
    // Ten million and above are status frames; with a counter set they must not
    // show up as an extra transponder.
    for (int repeat = 0; repeat < 3; ++repeat) append_rc3(samples, 0x00989680u, 0x05, 0.2f);
    for (int repeat = 0; repeat < 3; ++repeat) append_rc3(samples, 2504262u, 0x00, 0.2f);
    const auto passings = decode(samples);
    check(passings.size() == 1, "status frames are filtered");
    if (!passings.empty()) check(passings.front().id == 2504262u, "only the real id");
}

void rc3_inverted_polarity() {
    // Some makers start the init phase the other way round, which inverts the
    // whole frame. The payload polarity is ambiguous, so it must still decode.
    std::vector<IqSample> samples;
    for (int repeat = 0; repeat < 3; ++repeat) append_rc3(samples, 424242u, 0x00, 0.9f, -1.0f);
    const auto passings = decode(samples);
    check(passings.size() == 1, "inverted polarity decodes");
    if (!passings.empty()) check(passings.front().id == 424242u, "inverted polarity id");
}

void old_ambrc_all_ones_frames() {
    // Old AMBrc transponders mark ordinary frames with 0xFF; without a status
    // frame of the same id before them they are real passings.
    std::vector<IqSample> samples;
    for (int repeat = 0; repeat < 3; ++repeat) append_rc3(samples, 700001u, 0xff, -0.4f);
    const auto passings = decode(samples);
    check(passings.size() == 1, "0xFF frames without a status frame are passings");
    if (!passings.empty()) check(passings.front().id == 700001u, "0xFF frame id");
}

void status_frame_bans_following_all_ones_frames() {
    std::vector<IqSample> samples;
    // A status message with the same top id byte first, then the ambiguous
    // 0xFF frame: the latter is a status message too and must be dropped.
    for (int repeat = 0; repeat < 3; ++repeat) append_rc3(samples, 700002u, 0xf9, 0.15f);
    for (int repeat = 0; repeat < 3; ++repeat) append_rc3(samples, 700002u, 0xff, 0.15f);
    const auto status_only = decode(samples);
    check(status_only.empty(), "status and following 0xFF frames yield no passing");

    // The ban is specific to 0xFF; ordinary frames of the same id still count.
    for (int repeat = 0; repeat < 3; ++repeat) append_rc3(samples, 700002u, 0x00, 0.15f);
    const auto with_real = decode(samples);
    check(with_real.size() == 1, "ordinary frames survive the ban");
    if (!with_real.empty()) check(with_real.front().id == 700002u, "unbanned ordinary id");
}

void timestamped_feed_still_works() {
    std::vector<IqSample> samples;
    append_rc3(samples, 2504263u, 0x00, 0.0f);
    append_rc3(samples, 2504263u, 0x00, 0.0f);

    IqDecoder decoder;
    std::vector<IqPassing> passings;
    decoder.set_callback([&passings](const IqPassing& passing) { passings.push_back(passing); });
    const std::vector<IqSample> prefix(500, {0.0f, 0.0f});
    decoder.feed(prefix, 100'000);
    decoder.feed(samples, 300'000);
    decoder.flush();
    check(passings.size() == 1, "timestamped rc3 passing");
    if (!passings.empty()) check(passings.front().timestamp_us >= 300'000, "timestamp anchor");
}

}  // namespace

int main() {
    yurlaps_still_decodes();
    rc3_decodes();
    mixed_protocols();
    rc3_status_frames_are_not_ids();
    rc3_inverted_polarity();
    old_ambrc_all_ones_frames();
    status_frame_bans_following_all_ones_frames();
    timestamped_feed_still_works();
    if (failures != 0) {
        std::printf("%d checks failed\n", failures);
        return 1;
    }
    std::printf("iq tests passed\n");
    return 0;
}
