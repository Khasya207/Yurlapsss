# AMB / RC Hourglass (RC3) support

`decoder-native` also decodes AMBrc and RC Hourglass transponders ("RC3").
They are reported as `YUL` transponders, so nothing downstream changes.
Every fact below was established by reading public material about these
transponders and by round-tripping our own encoder against a reference
decoder; the code is our own.

## Frame

Same geometry as YLP-1, so one scanner pass covers both:

| Symbols | Content |
|---|---|
| 0..3 | init phase (constant) |
| 4..19 | marker `0x51e4` |
| 20..99 | payload, differential BPSK |
| 100..103 | tail, phase held |

The marker is a plain BPSK pattern like YLP-1's, so the coherent matched
filter and the SNR/MER front end are reused. Only the payload is differential,
which is what the RC3 decoder expects: a differential symbol is the phase
change between two adjacent symbols, so the payload is immune to a constant
carrier offset but not to noise.

The payload's differential chain restarts at the first payload symbol with a
zero reference. The last marker bit is `0`, so the first payload symbol equals
its own data bit and needs no special case.

## Payload

80 channel symbols = 40 input bits = 24-bit id + 8-bit status interleaved
(one status bit, then three id bits, repeating), followed by eight zero bits.
K=24, rate 1/2 convolutional code with generator polynomials `0xEEC20F` and
`0xEEC20D`, mapped to the channel by differential encoding. Bits are sent
most-significant first.

Because the interleave puts a status bit first, the received 32-bit word is
`s0 i23 i22 i21 s1 i20 ... i0 s7`: the id bits are shifted by one position per
status bit, so the message is assembled by walking the 32 bits and taking each
one to a different accumulator rather than by slicing halves.

## Decoding

`src/rc3.cpp` first runs a strict decoder: it reverses the differential chain,
checks the parity relation each codeword must satisfy, and requires eight zero
tail bits. A frame that fails is retried with a beam search (128 paths, up to
six corrupted channel symbols). Random noise never reached the strict decoder
and no noise frame survived the beam search in testing, which is the only
integrity check this protocol has — RC3 has no CRC.

The IQ front end demodulates with a constant phase and with a carrier-slope
estimate, tries both payload polarities of each, and keeps the result from the
demodulation with the higher MER. A carrier offset can rotate a payload far
enough that the constant-phase demodulation still yields a valid but wrong
codeword, so both hypotheses are needed; the polarity differs per maker.

## Status bytes

- `(status & 0x07) == 0`: an ordinary frame, reported.
- otherwise: a status, time-sync or validation frame, not a passing.
- ids of 10,000,000 and above are pseudo ids of such frames and are never
  reported, except when the counter nibble is zero.
- Old AMBrc transponders send *ordinary* frames with `status == 0xFF`, the same
  byte newer models use for status messages. So an `0xFF` frame is only
  dropped when a status frame with the same id high byte arrived in the
  250 ms before it, otherwise it is reported. A conditional ban keeps that
  decision for the rest of the session.

The window is measured on sample-index timestamps, so a replay behaves like
the live capture did. The whole rule lives in `AmbBlacklist` in `src/rc3.cpp`,
fed from the decoder once a frame decodes and before it is reported.

## Limits

The payload has no length or address field beyond the tail bits. A very noisy
frame can therefore decode to a wrong id; the passing grouping (two frames in
40 ms) and the status filtering absorb most of that, like on other decoders.

## OpenStint

OpenStint decodes these transponders too. The port here is behavioural: the
frame facts, status semantics and blacklist window follow it, the code does
not. No OpenStint or RC Hourglass source or license file is included.
