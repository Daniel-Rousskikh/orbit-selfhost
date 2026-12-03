# Experimental Linux host fork

Orbit's Linux host patches adapt Sunshine's headless X11 framebuffer detection, loopback session count, PipeWire capture and encoder selection. The transport code distinguishes negotiated CPU memory buffers from DMA-BUF buffers and rebuilds the encoder path when the negotiated type changes. The normal host installer downloads the unmodified upstream release.

From the repository root, fetch and prepare the development source and run the hardware-independent transport test.

```sh
node scripts/fetch-upstreams.mjs Sunshine
python3 scripts/prepare-sunshine.py
git -C external/Sunshine submodule update --init --recursive
mkdir -p build
c++ -std=c++17 -Iexternal/Sunshine/src/platform/linux platform/linux/test-pipewire-transport.cpp -o build/test-transport
./build/test-transport
```

Use Sunshine's build instructions for the toolchain and distribution you plan to support. The overlay targets commit `7c8926d7019d99881986fb53fb4bba7d98daa606`. The prepare script verifies the revision and applies the complete patch set, preserving an already prepared tree. Actual capture, encoding and input require a compatible Linux desktop and hardware. [Sunshine source and build instructions](https://github.com/SunshineStream/Sunshine/tree/7c8926d7019d99881986fb53fb4bba7d98daa606)
