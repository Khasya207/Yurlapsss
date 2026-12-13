#pragma once

#include <array>
#include <cstddef>
#include <cstdint>
#include <map>
#include <optional>
#include <set>

namespace yurlaps::decoder {

// RC3 / AMBrc / RC Hourglass transponder frames.
//
// The frame shape matches YLP-1 (4 init symbols, 16 symbol preamble, 80 symbol
// payload) but the preamble differs (0x51e4) and the payload is differential
// BPSK. The 80 payload symbols are a K=24, rate 1/2 convolutional code
// (polynomials 0xeec20f / 0xeec20d) of a 32 bit message plus an 8 bit zero
// tail. The 32 bit message carries a 24 bit transponder id and an 8 bit status
// code, interleaved one status bit per four message bits.
//
// Frame numbering used below: symbol 0..3 init, 4..19 preamble, 20..99
// payload, 100..103 tail.
constexpr std::uint16_t RC3_PREAMBLE = 0x51e4u;
constexpr std::size_t RC3_INIT_SYMBOLS = 4;
constexpr std::size_t RC3_PREAMBLE_SYMBOLS = 16;
constexpr std::size_t RC3_PAYLOAD_SYMBOLS = 80;
constexpr std::size_t RC3_TAIL_SYMBOLS = 4;
constexpr std::size_t RC3_MESSAGE_BITS = 32;
constexpr std::size_t RC3_INPUT_BITS = RC3_MESSAGE_BITS + 8;
constexpr std::size_t RC3_FRAME_SYMBOLS =
    RC3_INIT_SYMBOLS + RC3_PREAMBLE_SYMBOLS + RC3_PAYLOAD_SYMBOLS + RC3_TAIL_SYMBOLS;
constexpr std::uint32_t RC3_MAX_ID = 0x00ffffffu;
// AMB transponder ids are decimal, so anything at or above ten million is a
// status or time-sync message rather than a transponder.
constexpr std::uint32_t RC3_MAX_TRANSPONDER_ID = 9'999'999u;

struct Rc3Message {
    std::uint32_t id{};
    std::uint8_t status{};
};

// Soft input, 0..255 per symbol with 128 as the decision point. Rejects
// anything that is not a valid codeword; returns the interleaved id + status.
std::optional<Rc3Message> decode_rc3(
    const std::array<std::uint8_t, RC3_PAYLOAD_SYMBOLS>& softbits);

// Hard output (0 or 255), payload only. Used by the tests and the IQ fixture.
// The id is masked to its 24 bit field width.
std::array<std::uint8_t, RC3_PAYLOAD_SYMBOLS> encode_rc3(std::uint32_t id,
                                                         std::uint8_t status);

// Complete transmitted frame, one 0/1 per symbol. The differential chain is
// restarted with a zero reference at the payload, which is what the decoders
// (this one included) expect.
std::array<std::uint8_t, RC3_FRAME_SYMBOLS> encode_rc3_frame(std::uint32_t id,
                                                             std::uint8_t status);

// Splits a 32 bit RC3 message into its id and status code.
Rc3Message split_rc3_message(std::uint32_t message);

// Status and validation messages of newer AMB transponders carry their own
// "pseudo ids" that would otherwise be reported as extra transponders.
// Old AMBrc transponders send ordinary frames with every status bit set, so a
// status message can only condemn an id that sent one shortly before.
class AmbBlacklist {
public:
    static constexpr std::uint64_t WINDOW_US = 250'000;

    // Feed every successfully decoded frame; returns true when the id should be
    // reported as a passing.
    bool accept(std::uint64_t timestamp_us, std::uint32_t id, std::uint8_t status);
    bool banned(std::uint32_t id) const { return banned_.contains(id); }

private:
    std::map<std::uint8_t, std::uint64_t> last_status_us_;
    std::set<std::uint32_t> banned_;
};

}  // namespace yurlaps::decoder
