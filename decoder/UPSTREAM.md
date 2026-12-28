# Embedded decoder source

The native decoder in this directory is synchronized from the YurLapsDecoder
repository (`Khasya207/Yurlaps-Decoder`). Keep the decoder repository as the
source of protocol changes.

The Windows workflow does not build this copy: it downloads the pinned release
asset (`DECODER_RELEASE_TAG` in `.github/workflows/build-windows.yml`) and only
verifies it. This directory is the reference copy, used for review, local
builds and `tools/verifikasi_file.py` checks, so re-synchronize it whenever the
pinned tag changes:

```sh
rsync -a --delete <Yurlaps-Decoder>/decoder-native/src/ decoder/native/src/
rsync -a --delete <Yurlaps-Decoder>/decoder-native/include/ decoder/native/include/
rsync -a --delete <Yurlaps-Decoder>/decoder-native/tests/ decoder/native/tests/
cp <Yurlaps-Decoder>/decoder-native/CMakeLists.txt decoder/native/
cp <Yurlaps-Decoder>/decoder-native/README.md decoder/native/
```

`LICENSE`, `NOTICES.txt`, and `licenses/` stay at the top of `decoder/` and
are not part of this source copy. They record the license and third-party
source obligations for the pinned Windows release; the build copies them to
`vendor/decoder/` with `tools/siapkan_lisensi_decoder.py` and verifies the
source archive hashes before and after PyInstaller.
