// Exercise the actual Sunshine transport policy without GPU or PipeWire side effects.
// SPDX-License-Identifier: GPL-3.0-only
#include "pipewire_transport.h"
#include <cassert>
#include <iostream>
using namespace pipewire::transport;
int main() {
  state capture;
  assert(choose_encoder(capture.select(), true) == encoder_path::unavailable);
  assert(!capture.accepts(type::memory));
  // Advertised DMA-BUF import support must not override negotiated CPU buffers.
  assert(!capture.update(type::memory));
  assert(choose_encoder(capture.select(), true) == encoder_path::cpu_upload);
  assert(choose_encoder(type::memory, false) == encoder_path::cpu_upload);
  assert(capture.accepts(type::memory));
  assert(!capture.accepts(type::dmabuf));
  assert(!capture.accepts(type::unknown));
  // Same-format callbacks must not spuriously reset a working encoder.
  assert(!capture.update(type::memory));
  // A real transport renegotiation must request rebuild and block both mixed paths.
  assert(capture.update(type::dmabuf));
  assert(!capture.accepts(type::dmabuf));
  assert(!capture.accepts(type::memory));
  assert(choose_encoder(capture.select(), true) == encoder_path::gpu_import);
  assert(capture.accepts(type::dmabuf));
  // Incompatible GPU import cannot be silently treated as RAM pixels.
  assert(choose_encoder(type::dmabuf, false) == encoder_path::unavailable);
  assert(capture.update(type::memory));
  assert(!capture.accepts(type::memory));
  assert(choose_encoder(capture.select(), true) == encoder_path::cpu_upload);
  assert(capture.accepts(type::memory));
  // Format removal/reconnect must not reuse the old encoder choice.
  assert(capture.update(type::unknown));
  assert(!capture.accepts(type::memory));
  capture.reset();
  assert(capture.negotiated() == type::unknown);
  assert(!capture.update(type::dmabuf));
  assert(choose_encoder(capture.select(), true) == encoder_path::gpu_import);
  std::cout << "PASS: negotiated memory/DMA-BUF selection, unknown formats, mismatch rejection, both renegotiation directions, reset\n";
}
