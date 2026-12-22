"""Synthetic incident generator.

Why synthetic: real multimedia logs are proprietary, so the public version of
this project needs a corpus it can ship.  The generator is built so that the
evaluation is still honest:

* every event has message templates that are **held out of training**: two
  development sets (``test_ood``, ``test_fresh``) and a final set
  (``test_final``) that is scored once, each with unseen component names and
  device names;
* numbers, codes, device names and a third of the component names are
  sampled, so they cannot be memorised -- the model has to copy them;
* most samples carry up to four distractor lines from unrelated components,
  often with tempting numbers in them;
* a ``test_noisy`` split adds typos and shouting (never seen in training) and
  always has two to four distractors.

Invariant (checked in tests): every copy-field value of the gold record is a
contiguous token span of the input text.

Component names are taken from open-source Android / mainline Linux where a
real name exists; device identifiers are randomly generated and any match with
a real part number is coincidental.  Messages are written for this project and
are not quotes of any real driver.
"""
from __future__ import annotations

import math
import random
import re
from dataclasses import dataclass, field

from .schema import COPY_FIELDS

# --------------------------------------------------------------------------
# value pools
# --------------------------------------------------------------------------
ERRNOS = [-5, -11, -12, -16, -19, -22, -32, -62, -71, -74, -84, -110, -121, -517, -524]
RESOLUTIONS = [
    (1280, 720), (1920, 1080), (2560, 1440), (3840, 2160), (7680, 4320), (4000, 3000),
    (4080, 3060), (8160, 6120), (9248, 6936), (1440, 3120), (1080, 2340), (2400, 1080),
    (720, 480), (640, 480), (3200, 1440), (4096, 2160), (1344, 2992), (2268, 4032),
]
FPS = [15, 24, 25, 30, 48, 50, 60, 90, 120, 144, 240, 480, 960]
CODECS = ["hevc", "HEVC", "h264", "H264", "H.264", "avc", "AVC", "av1", "AV1", "vp9", "VP9", "h265", "H.265", "vp8", "mpeg4"]


def _pool(rng: random.Random, makers, n):
    out = set()
    while len(out) < n:
        out.add(rng.choice(makers)(rng))
    return sorted(out)


def _d(rng, k):
    return "".join(rng.choice("0123456789") for _ in range(k))


def _l(rng, k):
    return "".join(rng.choice("abcdefghjkmnpqrstuvwxyz") for _ in range(k))


_SENSOR = [
    lambda r: "imx" + _d(r, 3),
    lambda r: "ov" + _d(r, 2) + _l(r, 1) + _d(r, 2),
    lambda r: "s5k" + _l(r, 2) + _d(r, 1),
    lambda r: "gc" + _d(r, 2) + _l(r, 1) + _d(r, 1),
    lambda r: "hi" + _d(r, 4),
]
_PANEL = [
    lambda r: "ams" + _d(r, 3) + _l(r, 2) + _d(r, 2),
    lambda r: "s6e3" + _l(r, 2) + _d(r, 1),
    lambda r: "nt36" + _d(r, 3),
    lambda r: "td43" + _d(r, 2),
    lambda r: "DSI-" + _d(r, 1),
    lambda r: "DP-" + _d(r, 1),
]
_AUDIO = [
    lambda r: "pcm" + _d(r, 1) + r.choice("pc"),
    lambda r: "hw:" + _d(r, 1) + "," + _d(r, 1),
    lambda r: "cs35l" + _d(r, 2),
    lambda r: "tfa98" + _d(r, 2),
    lambda r: "max98" + _d(r, 3),
    lambda r: "wm" + _d(r, 4),
]
_seed = random.Random(20261221)
DEVICES = {
    "camera": {"train": _pool(_seed, _SENSOR, 40), "ood": _pool(_seed, _SENSOR, 20)},
    "codec": {"train": [], "ood": []},
    "display": {"train": _pool(_seed, _PANEL, 36), "ood": _pool(_seed, _PANEL, 18)},
    "audio": {"train": _pool(_seed, _AUDIO, 36), "ood": _pool(_seed, _AUDIO, 18)},
}
for _s in DEVICES.values():  # held-out names must really be unseen
    _s["ood"] = [d for d in _s["ood"] if d not in _s["train"]]
DEV_MAKERS = {"camera": _SENSOR, "codec": _SENSOR, "display": _PANEL, "audio": _AUDIO}
HELD_OUT_DEVICES = {d for _s in DEVICES.values() for d in _s["ood"]}
# Device families that appear only in the final test set: unseen prefixes, not just unseen instances.
FINAL_MAKERS = {
    "camera": [lambda r: "sc" + _d(r, 3) + _l(r, 2), lambda r: "ar" + _d(r, 4)],
    "codec": [lambda r: "sc" + _d(r, 3) + _l(r, 2)],
    "display": [lambda r: "rm69" + _d(r, 3), lambda r: "ili" + _d(r, 4)],
}

TAGS = {
    "camera": {
        "user": ["Camera3-Device", "Camera3-Stream", "CameraService", "CameraProviderManager", "CameraDeviceClient", "CamHal", "IspHal"],
        "kernel": ["exynos-is", "csis", "fimc-lite", "cam-sensor", "isp"],
        "ood": ["Camera3-OutputStream", "SensorHal", "mipi-csis"],
    },
    "codec": {
        "user": ["MediaCodec", "CCodec", "CCodecBufferChannel", "Codec2Client", "ACodec", "NuPlayerDecoder", "MediaCodecSource"],
        "kernel": ["s5p-mfc", "mfc", "vcodec", "v4l2-m2m"],
        "ood": ["Codec2-InputBufferManager", "MediaRecorder", "vpu"],
    },
    "display": {
        "user": ["SurfaceFlinger", "HWComposer", "DisplayDevice", "RenderEngine", "hwc-display", "Choreographer"],
        "kernel": ["exynos-drm", "decon", "samsung-dsim", "drm", "panel"],
        "ood": ["hwc-drm", "DisplayManagerService", "dpu"],
    },
    "audio": {
        "user": ["AudioFlinger", "AudioTrack", "audio_hw_primary", "AudioPolicyManager", "AudioStreamOut", "APM"],
        "kernel": ["samsung-i2s", "asoc", "snd_soc", "abox"],
        "ood": ["AudioALSAStream", "sound-card", "AAudio"],
    },
}

FINAL_TAGS = {
    "camera": ["CameraHalAdapter", "isp-core", "ImagingService"],
    "codec": ["VideoDecoderShim", "mfc-dec", "CodecWorker"],
    "display": ["drm-bridge", "PanelService", "dsi-host"],
}
HELD_OUT_TAGS = {t for v in TAGS.values() for t in v["ood"]} | {t for v in FINAL_TAGS.values() for t in v}
# Pieces for random component names (training only).  See the note in Generator._random_tag.
TAG_WORDS = ["Cam", "Camera", "Video", "Vid", "Codec", "Media", "Disp", "Display", "Panel", "Frame", "Buffer", "Stream", "Session", "Pipe",
             "Core", "Dev", "Hw", "Sys", "Gfx", "Img", "Isp", "Enc", "Dec", "Vsync", "Layer", "Surface", "Audio", "Snd", "Pcm", "Mixer", "Sensor", "Lens"]
TAG_SUFFIX = ["Hal", "Service", "Manager", "Client", "Provider", "Thread", "Device", "Node", "Source", "Sink", "Channel", "Controller",
              "Engine", "Monitor", "Proxy", "Impl", "Worker", "Adapter", "Shim", "Driver"]

CODE_P = ["rc={code}", "err {code}", "ret={code}", "error {code}", "status {code}", "({code})", "errno={code}", "err={code}"]
CODE_P_OOD = ["result {code}", "code: {code}"]
FPS_P = ["{fps}fps", "{fps} fps", "{fps} FPS", "fps={fps}"]
FPS_P_DISP = ["{fps}Hz", "{fps} Hz", "{fps}fps", "{fps} fps"]
MS_P = ["{ms} ms", "{ms}ms", "{ms} msec", "{ms}msec"]
MS_P_OOD = ["{ms} milliseconds", "{ms} millis"]
RES_FPS = ["{res}@{fps}", "{res}@{fps}fps", "{res} {fps}fps", "{res} at {fps} fps"]

# --------------------------------------------------------------------------
# events: severity weights (fatal, error, warn), train templates, held-out templates
# --------------------------------------------------------------------------
E = {}


def _ev(name, sub, sev, train, ood):
    E[name] = {"sub": sub, "sev": sev, "train": train, "ood": ood}


_ev("sensor_i2c_fail", "camera", (2, 7, 1), [
    "i2c [write|read] [failed|error] for {dev} addr 0x{hex2} reg 0x{hex4} {code_p}",
    "{dev}: [failed to|could not|unable to] [write|read] register 0x{hex4}, {code_p}",
    "sensor {dev} i2c transfer [failed|timed out] on bus {int1} {code_p}",
    "[CCI|I2C] [transaction|xfer] [error|failure] on {dev} (slave 0x{hex2}): {code_p}",
    "probe of {dev} failed: no ack from 0x{hex2}, {code_p}",
], [
    "{dev} not responding on bus {int1}, giving up ({code_p})",
    "lost communication with image sensor {dev}; last i2c op returned {code}",
])
_ev("request_timeout", "camera", (2, 6, 2), [
    "request {id} timed out after {ms_p}[, flushing| - flushing pipeline|]",
    "[capture|preview] request {id} [not completed|did not complete] in {ms_p}, {code_p}",
    "wait for [result|shutter|buffer] of frame {id} timed out ({ms_p})",
    "HAL [did not return|failed to return] result for request {id} within {ms_p}; {code_p}",
    "timeout waiting for sensor {dev} frame {id}: waited {ms_p}",
], [
    "frame {id} stuck in pipeline for {ms_p}, declaring device error {code_p}",
    "no capture result received for req {id}; watchdog expired at {ms_p}",
])
_ev("stream_config_fail", "camera", (1, 8, 1), [
    "configureStreams [failed|error] for {res_fps}: {code_p}",
    "[failed to|cannot|unable to] configure [output|preview|video] stream {res} {fps_p} {code_p}",
    "stream configuration {res} {fps_p} [rejected|not supported] by HAL, {code_p}",
    "createStream: [unsupported|invalid] size {res} for format 0x{hex2}, {code_p}",
    "session config [failed|rejected]: stream {int1} {res_fps} exceeds sensor {dev} capability",
], [
    "HAL refused stream combination ({res} at {fps_p}); returned {code}",
    "could not bring up {res} output on {dev}: endpoint negotiation failed {code_p}",
])
_ev("frame_drop", "camera", (0, 3, 7), [
    "dropped {n} frames in last {ms_p} ({res_fps})",
    "frame drop detected: {n} [frames|buffers] lost, sensor {dev} {res_fps}",
    "{n} frames dropped [due to|because of] [buffer starvation|slow consumer|late SOF] at {fps_p}",
    "[preview|video|recording] stream dropping frames: {n} in {ms_p}",
    "SOF/EOF mismatch on {dev}, skipped {n} frames",
], [
    "consumer too slow, discarded {n} buffers over {ms_p} while streaming {res}",
    "{dev} output discontinuity: {n} frames missing at {fps_p}",
])
_ev("csi_crc_error", "camera", (1, 6, 3), [
    "CSI-2 [CRC|ECC] error on lane {int1}, {n} corrupted [frames|packets] from {dev}",
    "MIPI [CRC|ECC|checksum] [error|mismatch] detected on {dev}: {n} bad [packets|lines]",
    "csiphy{int1}: {n} [CRC|ECC] errors, {code_p}",
    "[rx|receiver] reported {n} [packet|line] CRC failures for sensor {dev}",
    "D-PHY lane {int1} error status 0x{hex4}: {n} ECC errors on {dev}",
], [
    "corrupted long packets from {dev}: crc mismatch count {n}",
    "{n} frames with payload checksum errors on CSI port {int1} ({dev})",
])
_ev("af_converge_timeout", "camera", (0, 2, 8), [
    "[AF|AE|AWB] did not converge within {ms_p}",
    "[autofocus|auto exposure] convergence timeout after {ms_p} on {dev}",
    "3A [not converged|unstable] after {n} frames ({ms_p}), proceeding with capture",
    "[AF|PDAF] scan timed out: {ms_p}, lens position 0x{hex4}",
    "{dev}: [focus|exposure] search exceeded {ms_p} budget",
], [
    "gave up waiting for 3A lock on {dev} ({ms_p} elapsed)",
    "focus sweep still hunting after {n} frames; aborting at {ms_p}",
])

_ev("decoder_init_fail", "codec", (2, 7, 1), [
    "[failed to|could not|unable to] [configure|initialize|start] {codec} decoder for {res}: {code_p}",
    "{codec} decoder [init|configure|allocation] failed {code_p} ({res})",
    "[component|codec] c2.[vendor|android].{codec}.decoder [failed to start|start failed], {code_p}",
    "createDecoder: no [hardware|hw] instance available for video/{codec} {res}, {code_p}",
    "decoder open failed for {codec} {res_fps} {code_p}",
], [
    "bring-up of {codec} decode session at {res} aborted, driver returned {code}",
    "out of decoder instances while opening {codec} stream ({res}); {code_p}",
])
_ev("bitstream_error", "codec", (0, 5, 5), [
    "{codec} bitstream [corruption|error], concealed {n} [macroblocks|CTUs|blocks]",
    "[corrupt|damaged|invalid] {codec} [NAL unit|slice|frame], {n} [macroblocks|CTUs] concealed",
    "decode error in {codec} stream: {n} [corrupted|missing] [slices|NAL units], {code_p}",
    "error concealment [applied|active] for {n} blocks ({codec})",
    "{codec} parser: [invalid|broken] [SPS|PPS|slice header], skipped {n} [units|frames]",
], [
    "{n} undecodable units in {codec} elementary stream, output may show artifacts",
    "syntax violation in {codec} input; decoder recovered after dropping {n} pictures",
])
_ev("unsupported_profile", "codec", (0, 6, 4), [
    "unsupported [profile|level|profile/level] for {codec} {res_fps}",
    "{codec} [profile|level] 0x{hex2} [not supported|unsupported] at {res}",
    "[no decoder|no codec] [supports|found for] {codec} {res} {fps_p}",
    "format [rejected|not supported]: {codec} {res_fps} exceeds [max level|performance point|capability]",
    "{codec} 10-bit {res} not supported by hardware[, falling back to software|]",
], [
    "stream needs a {codec} tier beyond this chip's limits ({res} {fps_p})",
    "capability check failed for {codec} content at {res}",
])
_ev("encoder_frame_drop", "codec", (0, 3, 7), [
    "encoder dropped {n} frames, target {fps_p} {res}",
    "{codec} encoder [overloaded|falling behind|too slow]: {n} frames dropped at {res_fps}",
    "[rate control|RC] dropped {n} frames to meet bitrate ({codec} {res})",
    "input queue full, {n} [frames|buffers] dropped before encode ({fps_p})",
    "recording: {n} frames skipped by {codec} encoder",
], [
    "{codec} encode can't keep up with {fps_p} source, {n} pictures skipped",
    "{n} input surfaces discarded ahead of the {res} encode session",
])
_ev("output_buffer_timeout", "codec", (1, 5, 4), [
    "dequeueOutputBuffer timed out after {ms_p}",
    "[no output|output stalled] from {codec} [decoder|encoder] for {ms_p}",
    "timed out waiting for output buffer ({ms_p}), {n} [inputs|frames] pending",
    "[output|capture] queue [empty|starved] for {ms_p} on {codec} session {int1}",
    "codec not producing output: last buffer {ms_p} ago",
], [
    "{codec} pipeline silent for {ms_p}; {n} frames queued and nothing rendered",
    "waited {ms_p} on the capture port without a single dequeue",
])
_ev("hw_watchdog_reset", "codec", (6, 4, 0), [
    "[hardware|hw] codec watchdog fired after {ms_p}, resetting core {code_p}",
    "[mfc|vpu|vcodec] core [hang|hung|unresponsive] detected, [reset|recovery] triggered after {ms_p}",
    "watchdog: [decoder|encoder] instance {int1} stuck for {ms_p}, {code_p}",
    "firmware [not responding|unresponsive] for {ms_p}; [reloading|restarting] codec firmware",
    "codec [core|firmware] [crashed|hang], sys error 0x{hex4}, {code_p}",
], [
    "video core frozen; forced restart issued {ms_p} after last interrupt ({code_p})",
    "no heartbeat from codec firmware in {ms_p}, tearing down all sessions",
])

_ev("vsync_missed", "display", (0, 2, 8), [
    "missed {n} vsyncs[, frame took {ms_p}|]",
    "[jank|janky frame] detected: {n} [vsyncs|frames] missed at {fps_p}",
    "frame [deadline|presentation] missed by {ms_p} ({n} vsyncs)",
    "Skipped {n} frames![ The application may be doing too much work on its main thread.|]",
    "composition took {ms_p}, missed {n} vsync periods at {fps_p}",
], [
    "present fence signalled {ms_p} late; {n} refresh periods lost",
    "{n} consecutive frames overran the {fps_p} budget",
])
_ev("panel_underrun", "display", (1, 6, 3), [
    "[DSI|display] [underrun|underflow] on panel {dev} at {res_fps}",
    "{n} [underrun|underflow] [events|interrupts] on {dev} ({res})",
    "[FIFO|pixel] underflow detected: {n} occurrences, mode {res_fps}",
    "decon{int1}: underrun irq, count={n}, panel {dev}",
    "pixel clock [starvation|underflow] on {dev}, {n} lines repeated",
], [
    "scanout ran dry {n} times while driving {dev} in {res} mode",
    "{dev}: controller could not feed pixels fast enough at {fps_p}",
])
_ev("mode_set_fail", "display", (1, 8, 1), [
    "[failed to|could not|unable to] set mode {res_fps} on {dev}: {code_p}",
    "setActiveConfig [failed|rejected] for {res} {fps_p} {code_p}",
    "mode switch to {res_fps} failed {code_p}",
    "atomic commit [failed|rejected] for mode {res} {fps_p}: {code_p}",
    "{dev}: [refresh rate|mode] change to {fps_p} [failed|timed out], {code_p}",
], [
    "{dev} would not accept timing {res_fps}; kernel says {code}",
    "resolution change request ({res}) bounced by the driver with {code_p}",
])
_ev("hwc_validate_fail", "display", (0, 6, 4), [
    "validateDisplay failed: {code_p}, falling back to client composition",
    "[presentDisplay|validateDisplay|presentOrValidate] [failed|error] {code_p}",
    "HWC [rejected|could not handle] {n} layers, {code_p}",
    "composition strategy [failed|rejected] for display {int1}: {code_p}",
    "[overlay|plane] [assignment|allocation] failed for {n} layers[, using GPU|]",
], [
    "hardware composer gave up on {n} surfaces and handed them to GLES ({code_p})",
    "layer stack could not be validated; composer status {code}",
])
_ev("link_training_fail", "display", (2, 7, 1), [
    "[DP|DisplayPort|eDP] link training failed after {n} attempts",
    "link training [failed|unsuccessful] at [1.62|2.7|5.4|8.1]Gbps, {n} retries, {code_p}",
    "[clock recovery|channel equalization] failed on lane {int1} after {n} tries",
    "[HDMI|DP] [link|sink] [lost|down] after {n} training attempts {code_p}",
    "{dev}: link training [timeout|failure], retried {n} times",
], [
    "external display handshake never settled ({n} passes), {code_p}",
    "sink on {dev} rejected every voltage swing level in {n} rounds",
])
_ev("te_timeout", "display", (2, 6, 2), [
    "TE [signal|irq] timeout after {ms_p} on {dev}",
    "[no TE|TE not received|missing tearing effect signal] from panel {dev} for {ms_p}",
    "wait for [TE|vblank|frame done] timed out ({ms_p})",
    "{dev}: [frame done|pp done|vblank] wait timeout {ms_p}, {code_p}",
    "panel [not responding|dead]: TE check failed after {ms_p}",
], [
    "tearing-effect pulse absent for {ms_p}; marking {dev} as unresponsive",
    "{dev} stopped acknowledging frames ({ms_p} since last sync)",
])

_ev("pcm_xrun", "audio", (0, 3, 7), [
    "[underrun|xrun|overrun] on pcm {dev}, {n} frames lost",
    "{dev}: [XRUN|underrun] detected, [restarting|recovering] stream",
    "write to {dev} blocked for {ms_p}, [underrun|xrun] occurred",
    "[playback|capture] [underrun|overrun]: {n} frames [dropped|lost] on {dev}",
    "mixer thread [underrun|starved], {n} frames of silence written",
], [
    "ring buffer for {dev} ran empty; padded {n} frames",
    "{dev} starved for {ms_p}, glitch audible",
])
_ev("route_set_fail", "audio", (0, 8, 2), [
    "[failed to|could not] set audio route to {dev}: {code_p}",
    "setParameters routing=0x{hex4} failed {code_p}",
    "[device|path] switch to [speaker|headset|earpiece|usb] failed, {code_p}",
    "mixer path [apply|update] failed for {dev} {code_p}",
    "createAudioPatch [failed|rejected]: {code_p}",
], [
    "could not re-route output to {dev}; HAL replied {code}",
    "audio patch to the new sink was refused ({code_p})",
])
_ev("dsp_timeout", "audio", (3, 6, 1), [
    "DSP did not respond [in|within] {ms_p}",
    "[ADSP|audio DSP|abox] [IPC|command] timeout after {ms_p}, {code_p}",
    "wait for DSP [ack|response] timed out ({ms_p})",
    "[offload|effect] command 0x{hex4} to DSP timed out: {ms_p}",
    "DSP [boot|firmware load] timeout {ms_p} {code_p}",
], [
    "audio coprocessor silent for {ms_p}, assuming crash",
    "no reply from signal processor to opcode 0x{hex4} ({ms_p})",
])
_ev("codec_reg_fail", "audio", (1, 8, 1), [
    "ASoC: [failed to|unable to] write register 0x{hex4} on {dev}: {code_p}",
    "{dev}: [regmap|register] [write|read] [failed|error] at 0x{hex4} {code_p}",
    "codec {dev} [i2c|spi] [error|failure], reg 0x{hex4}, {code_p}",
    "amp {dev} [not responding|init failed]: {code_p}",
    "snd_soc_component_update_bits failed for {dev} {code_p}",
], [
    "{dev} ignored register update 0x{hex4} (bus said {code})",
    "lost contact with amplifier {dev}; {code_p}",
])
_ev("stream_open_fail", "audio", (1, 8, 1), [
    "[cannot|failed to|unable to] open [output|input] stream on {dev}: {code_p}",
    "pcm_open [failed|error] for {dev}: {code_p}",
    "openOutput [failed|returned error] {code_p} for device 0x{hex4}",
    "adev_open_[output|input]_stream [failed|error] {code_p}",
    "[AudioTrack|AudioRecord] init failed {code_p}; [track|record] not created",
], [
    "{dev} refused to open at the requested configuration ({code_p})",
    "could not obtain a playback handle; lower layer reported {code}",
])
_ev("offload_stall", "audio", (0, 5, 5), [
    "offload [playback|stream] stalled for {ms_p}",
    "compress offload: no [drain|write] progress for {ms_p} on {dev}",
    "[offload|compress] thread [stuck|blocked] {ms_p}, {n} bytes pending",
    "A2DP [stall|stalled]: no data sent for {ms_p}",
    "[direct|offload] output not consuming data ({ms_p})",
], [
    "compressed stream on {dev} frozen; position unchanged for {ms_p}",
    "{n} bytes stuck in the offload queue after {ms_p}",
])

# --------------------------------------------------------------------------
# Second held-out set ("fresh").
#
# The first held-out templates were read during error analysis after training
# iteration 1, which makes them a development set in the strict sense.  These
# 36 were written before iteration 2 was evaluated, in plain domain wording,
# as a second engineer might log the same events.  They were then read during
# the error analysis that led to iteration 3, so they are a development set too.
# --------------------------------------------------------------------------
FRESH = {
    "sensor_i2c_fail": ["i2c bus error talking to {dev} at 0x{hex2}: {code_p}", "{dev} register access failed, {code_p}, sensor powered down"],
    "request_timeout": ["pipeline timeout: request {id} still pending after {ms_p}", "result for frame {id} never arrived ({ms_p}), {code_p}"],
    "stream_config_fail": ["stream setup failed: {res} {fps_p} is not a supported configuration, {code_p}", "unable to start {res_fps} stream on {dev}, {code_p}"],
    "frame_drop": ["{n} frames lost between sensor and ISP at {fps_p}", "frame loss on {dev}: {n} frames in {ms_p}"],
    "csi_crc_error": ["{dev}: CSI receiver saw {n} packets with bad CRC", "ECC failure count {n} on CSI lane {int1}, {code_p}"],
    "af_converge_timeout": ["autofocus failed to settle in {ms_p}", "AE convergence took more than {ms_p} ({n} frames) on {dev}"],
    "decoder_init_fail": ["{codec} decoder could not be created for {res}, {code_p}", "init of {codec} decoder failed at {res_fps}: {code_p}"],
    "bitstream_error": ["{codec} stream is corrupt: {n} slices could not be decoded", "detected {n} damaged NAL units in {codec} bitstream, {code_p}"],
    "unsupported_profile": ["cannot decode {codec} at {res_fps}: profile not supported", "{codec} level is above what the decoder supports ({res})"],
    "encoder_frame_drop": ["{codec} encoder skipped {n} frames at {fps_p}", "dropping {n} frames: encoder input queue is full ({res})"],
    "output_buffer_timeout": ["{codec} decoder produced no output buffer in {ms_p}", "output buffer wait timed out, {ms_p}, {n} frames pending"],
    "hw_watchdog_reset": ["codec watchdog timeout after {ms_p}; core reset, {code_p}", "decoder firmware hang detected ({ms_p}), restarting"],
    "vsync_missed": ["{n} vsyncs missed while compositing at {fps_p}", "frame was {ms_p} late, missed {n} vsyncs"],
    "panel_underrun": ["underrun detected on {dev}: {n} events at {res_fps}", "{dev} reported pixel underflow, {n} lines affected"],
    "mode_set_fail": ["mode set to {res_fps} failed on {dev}, {code_p}", "cannot switch {dev} to {fps_p}: commit rejected, {code_p}"],
    "hwc_validate_fail": ["HWC validate failed for {n} layers, {code_p}", "composition failed on display {int1}; validateDisplay returned {code}"],
    "link_training_fail": ["link training on {dev} failed {n} times, {code_p}", "DP link could not be trained after {n} retries"],
    "te_timeout": ["no TE signal from {dev} in {ms_p}", "timed out after {ms_p} waiting for TE on {dev}, {code_p}"],
}
for _e, _t in FRESH.items():
    E[_e]["fresh"] = _t


# --------------------------------------------------------------------------
# Final test set.
#
# Held-out sets A (``ood``) and B (``fresh``) were both read during error
# analysis, so they are development sets.  These 36 templates, their own
# component tags (FINAL_TAGS) and device families (FINAL_MAKERS) were written
# after iteration 2 and before iteration 3 was trained.  The split is scored
# once and nothing is changed afterwards.
# --------------------------------------------------------------------------
FINAL = {
    "sensor_i2c_fail": ["no response from {dev} on i2c, write to 0x{hex4} aborted ({code_p})", "i2c read from {dev} returned error, {code_p}"],
    "request_timeout": ["capture request {id} exceeded its {ms_p} deadline", "HAL result for request {id} overdue by {ms_p}, {code_p}"],
    "stream_config_fail": ["failed to set up {res} stream at {fps_p}: {code_p}", "stream config {res_fps} not accepted by {dev}, {code_p}"],
    "frame_drop": ["lost {n} frames from {dev} at {res_fps}", "{n} preview frames were dropped within {ms_p}"],
    "csi_crc_error": ["CRC check failed on {n} CSI-2 packets from {dev}", "{dev}: {n} MIPI packets failed ECC, {code_p}"],
    "af_converge_timeout": ["AF convergence not reached after {ms_p}", "3A still converging on {dev} after {n} frames ({ms_p})"],
    "decoder_init_fail": ["failed to open {codec} decoder ({res}): {code_p}", "{codec} decoder would not start at {res_fps}, {code_p}"],
    "bitstream_error": ["{codec} decode error: {n} corrupt slices concealed", "bad NAL unit in {codec} bitstream, {n} macroblocks lost, {code_p}"],
    "unsupported_profile": ["{codec} profile unsupported for {res_fps}", "hardware has no support for this {codec} level at {res}"],
    "encoder_frame_drop": ["{codec} encoder had to drop {n} frames ({res_fps})", "encoder queue overflow: {n} frames dropped at {fps_p}"],
    "output_buffer_timeout": ["timeout ({ms_p}) dequeuing an output buffer from the {codec} decoder", "no output buffer after {ms_p}; {n} frames still pending"],
    "hw_watchdog_reset": ["watchdog reset of codec core after {ms_p} hang, {code_p}", "codec firmware unresponsive ({ms_p}); core reset issued"],
    "vsync_missed": ["missed {n} vsyncs at {fps_p}, frame time {ms_p}", "{n} frames missed their vsync deadline"],
    "panel_underrun": ["panel {dev} underrun: {n} occurrences at {res_fps}", "display FIFO ran into underrun on {dev}, count {n}"],
    "mode_set_fail": ["failed to apply mode {res_fps} to {dev}: {code_p}", "mode change to {res} {fps_p} was rejected, {code_p}"],
    "hwc_validate_fail": ["validateDisplay error on display {int1}: {code_p}", "HWC could not validate {n} layers; {code_p}"],
    "link_training_fail": ["DisplayPort link training failed on {dev} after {n} attempts, {code_p}", "link training failure: {n} retries exhausted"],
    "te_timeout": ["TE timeout on panel {dev} after {ms_p}", "panel {dev} sent no TE for {ms_p}, {code_p}"],
}
for _e, _t in FINAL.items():
    E[_e]["final"] = _t


# --------------------------------------------------------------------------
# Lines that are warnings or errors but not multimedia incidents.
#
# A real log is mostly these.  The extractor has no "none of the above" event,
# so a separate relevance gate (sluice/gate.py) decides whether a line is an
# incident this model knows before its record is trusted.  Training and
# held-out templates are disjoint, components included; several are chosen to
# be confusable (an i2c failure on a touch controller, a "sensor" that is a
# fingerprint reader, timeouts with millisecond values).
# --------------------------------------------------------------------------
UNRELATED = {
    "train": {
        "user": [
            ("WifiService", "Failed to connect to network {id}: reason={int1}"),
            ("wpa_supplicant", "wlan0: CTRL-EVENT-DISCONNECTED bssid={hex2}:{hex2}:{hex2}:{hex2} reason={int1}"),
            ("BluetoothAdapter", "getState() failed, service not available"),
            ("bt_stack", "connection timeout, handle 0x{hex4}"),
            ("RILJ", "RIL_REQUEST_{id} error: RADIO_NOT_AVAILABLE ret={code}"),
            ("ActivityManager", "ANR in com.[android|vendor].[settings|launcher|dialer] (pid {id}), reason: Input dispatching timed out"),
            ("PackageManager", "Failed to parse package {id}: INSTALL_FAILED_[INVALID_APK|INSUFFICIENT_STORAGE]"),
            ("StorageManagerService", "Failed to mount volume {hex4}: {code_p}"),
            ("BatteryService", "battery temperature {id} exceeds limit, [throttling|shutting down]"),
            ("art", "Throwing OutOfMemoryError: failed to allocate {id} bytes"),
            ("audit", "avc: denied { read } for pid={id} comm=[binder|main|init] scontext=u:r:[system_app|untrusted_app]:s0"),
            ("NetworkMonitor", "validation failed for network {id}, [captive portal|no internet]"),
            ("InputDispatcher", "channel {hex4} is unresponsive, waited {ms_p}"),
            ("GnssHal", "GNSS engine timeout after {ms_p}, restarting"),
            ("SensorService", "sensor event queue overflow, dropped {n} events"),
            ("lowmemorykiller", "Killing pid {id}, adj {id}, to free {id}kB"),
            ("Zygote", "Process {id} exited due to signal {int1}"),
            ("keystore2", "key operation failed: {code_p}"),
            ("Telecom", "call {id} disconnected: cause {int1}"),
            ("DownloadManager", "download {id} failed with HTTP {id}"),
        ],
        "kernel": [
            ("mmc0", "error {code} whilst initialising SD card"),
            ("usb 1-1", "device descriptor read/64, error {code}"),
            ("EXT4-fs", "error (device dm-{int1}): ext4_lookup: deleted inode referenced: {id}"),
            ("wlan", "firmware crashed, recovery in progress ({code_p})"),
            ("fts_ts", "i2c read failed {code_p}"),
            ("ufshcd", "command timeout, tag {int1}"),
            ("thermal", "critical temperature reached ({id} C), shutting down"),
            ("binder", "{id}:{id} transaction failed {id}, size {id}"),
            ("charger", "input current limit exceeded, {id} mA"),
            ("modem", "subsystem restart requested, reason {code}"),
        ],
    },
    "held": {
        "user": [
            ("Vold", "fsck failed on /dev/block/dm-{int1} with status {int1}"),
            ("ConnectivityService", "no default network for uid {id}"),
            ("NfcService", "NFC controller not responding, timeout {ms_p}"),
            ("FingerprintHal", "enroll failed: sensor read error {code_p}"),
            ("TouchController", "touch firmware update failed {code_p}"),
            ("UsbPortManager", "port status query failed, {code_p}"),
            ("PowerHal", "failed to set interactive hint: {code}"),
            ("Watchdog", "*** WATCHDOG KILLING SYSTEM PROCESS: Blocked in handler on main thread"),
            ("installd", "failed to dexopt package, status {int1}"),
        ],
        "kernel": [
            ("sdhci", "timeout waiting for hardware interrupt"),
            ("spi_master spi0", "transfer timed out after {ms_p}"),
            ("regulator", "vdd_cpu: over-current detected"),
            ("cpufreq", "failed to set frequency {id}: {code}"),
            ("pcie", "link down, attempting recovery ({n} retries)"),
        ],
    },
}


DISTRACT_LOGCAT = [
    ("I", "ActivityManager", "Displayed com.[android|sec|vendor].[camera|gallery|video|settings]/.Main: +{id}ms"),
    ("D", "CameraService", "[onTorchStatusChanged|notifyDeviceStateChange|updateStatus] for camera {int1}"),
    ("I", "MediaCodec", "[c2.android.[avc|hevc|vp9].decoder] [configured|started|flushed]"),
    ("D", "SurfaceFlinger", "[setPowerMode|onHotplug|commit] display {int1}"),
    ("I", "AudioFlinger", "[mixer|track] {id} [ready|started]"),
    ("V", "Camera3-Stream", "[getBuffer|returnBuffer] stream {int1} frame {id}"),
    ("I", "ThermalService", "[skin|cpu|battery] temp {id}"),
    ("D", "BufferQueueProducer", "[queueBuffer|dequeueBuffer] slot {int1} {res}"),
    ("I", "chatty", "uid={id} identical {int1} lines"),
    ("D", "Choreographer", "frame time {id} ns"),
    ("I", "WindowManager", "Relayout Window{{hex4} u0 StatusBar}"),
    ("D", "PowerManagerService", "[acquire|release] wakelock [WindowManager|AudioMix|CameraService]"),
]
DISTRACT_KERNEL = [
    ("6", "thermal", "thermal_zone{int1}: temp {id}"),
    ("6", "cpufreq", "policy{int1}: freq {id}000"),
    ("7", "binder", "{id}:{id} transaction complete"),
    ("6", "ion", "alloc {id} kB from system heap"),
    ("6", "dma-buf", "{id} bytes exported"),
    ("6", "wlan", "rx rate {id} tx rate {id}"),
    ("6", "usb", "new high-speed USB device number {int1}"),
    ("7", "healthd", "battery l={int1}{int1} v={id}"),
]
SEV_LOGCAT = {"fatal": "F", "error": "E", "warn": "W"}
SEV_KERNEL = {"fatal": "2", "error": "3", "warn": "4"}
SEV_TICKET = {"fatal": ["Critical", "Blocker", "critical"], "error": ["Major", "High", "major"], "warn": ["Minor", "Low", "minor"]}
SCENARIOS = [
    "During 8K recording,", "After resume from suspend,", "While switching to the ultrawide lens,",
    "On cold boot,", "During a video call,", "When rotating the device,", "With HDR playback,",
    "After the OTA update,", "Under thermal throttling,", "Intermittently,", "Reproduces 3 out of 10 runs:",
    "On the external monitor,", "With the screen recorder running,", "In slow-motion mode,",
]
TAILS = ["", "", " Device recovers after reboot.", " Not seen on the previous build.", " Logs attached.", " Needs triage."]

_ALT = re.compile(r"\[([^\[\]]*\|[^\[\]]*)\]")
_SLOT = re.compile(r"\{(\w+)\}")
RECORD_SLOTS = ("dev", "code", "res", "fps", "ms", "n", "codec")


# --------------------------------------------------------------------------
# Fragment-composed messages (training only)
#
# First training run memorised whole templates: 98.7% exact match in
# distribution, 18.8% on held-out phrasing (see docs/RESULTS.md, "iteration 1").
# The fix is on the data side.  Half of the training messages are now composed
# from fragments in random order -- a cue phrase for the event, one phrase per
# field, optional fillers -- so the model has to key on cue words and on the
# local wording around each value, not on sentence shape.
#
# Protocol note: cue phrases are re-orderings and inflections of wording that
# already occurs in the *training* templates.  Nothing was taken from the
# held-out templates, which stay unseen.
# --------------------------------------------------------------------------
CUES = {
    "sensor_i2c_fail": ["i2c write failed", "i2c read failed", "i2c read error", "i2c transfer failed", "i2c transfer timed out", "CCI transaction error", "I2C xfer failure", "no ack from sensor", "register write failed", "could not read register", "sensor probe failed"],
    "request_timeout": ["request timed out", "capture request not completed", "preview request did not complete", "wait for result timed out", "wait for shutter timed out", "HAL did not return result", "timeout waiting for sensor frame", "request timeout", "result timeout"],
    "stream_config_fail": ["configureStreams failed", "configureStreams error", "failed to configure stream", "cannot configure output stream", "stream configuration rejected", "stream configuration not supported", "createStream: unsupported size", "session config failed", "session config rejected", "invalid stream size"],
    "frame_drop": ["frame drop detected", "dropped frames", "frames dropped", "dropping frames", "frames lost", "buffers lost", "skipped frames", "SOF/EOF mismatch", "buffer starvation", "slow consumer"],
    "csi_crc_error": ["CSI-2 CRC error", "CSI-2 ECC error", "MIPI CRC error", "MIPI checksum mismatch", "ECC errors", "CRC errors", "packet CRC failures", "D-PHY lane error", "corrupted packets", "bad packets"],
    "af_converge_timeout": ["AF did not converge", "AE did not converge", "AWB did not converge", "autofocus convergence timeout", "auto exposure convergence timeout", "3A not converged", "3A unstable", "AF scan timed out", "PDAF scan timed out", "focus search exceeded budget", "exposure search exceeded budget"],
    "decoder_init_fail": ["failed to configure decoder", "could not initialize decoder", "unable to start decoder", "decoder init failed", "decoder configure failed", "decoder allocation failed", "decoder failed to start", "createDecoder: no hardware instance available", "decoder open failed"],
    "bitstream_error": ["bitstream corruption", "bitstream error", "corrupt NAL unit", "damaged slice", "invalid frame", "decode error in stream", "error concealment applied", "error concealment active", "invalid SPS", "broken PPS", "invalid slice header", "concealed macroblocks"],
    "unsupported_profile": ["unsupported profile", "unsupported level", "unsupported profile/level", "profile not supported", "level unsupported", "no decoder supports", "no codec found for", "format rejected", "format not supported", "exceeds max level", "exceeds performance point", "10-bit not supported by hardware"],
    "encoder_frame_drop": ["encoder dropped frames", "encoder overloaded", "encoder falling behind", "encoder too slow", "rate control dropped frames", "RC dropped frames", "input queue full", "frames dropped before encode", "frames skipped by encoder"],
    "output_buffer_timeout": ["dequeueOutputBuffer timed out", "no output from decoder", "no output from encoder", "output stalled", "timed out waiting for output buffer", "output queue empty", "capture queue starved", "codec not producing output"],
    "hw_watchdog_reset": ["hardware codec watchdog fired", "hw codec watchdog fired", "mfc core hang detected", "vpu core hung", "vcodec core unresponsive", "watchdog: decoder instance stuck", "watchdog: encoder instance stuck", "firmware not responding", "firmware unresponsive", "codec firmware crashed", "codec core hang", "resetting core", "restarting codec firmware"],
    "vsync_missed": ["missed vsyncs", "vsyncs missed", "jank detected", "janky frame detected", "frame deadline missed", "frame presentation missed", "Skipped frames!", "missed vsync periods", "composition took too long"],
    "panel_underrun": ["DSI underrun", "display underflow", "underrun on panel", "underflow events", "underrun interrupts", "FIFO underflow detected", "pixel underflow detected", "underrun irq", "pixel clock starvation", "pixel clock underflow"],
    "mode_set_fail": ["failed to set mode", "could not set mode", "unable to set mode", "setActiveConfig failed", "setActiveConfig rejected", "mode switch failed", "atomic commit failed", "atomic commit rejected", "refresh rate change failed", "mode change timed out"],
    "hwc_validate_fail": ["validateDisplay failed", "presentDisplay failed", "presentOrValidate error", "HWC rejected layers", "HWC could not handle layers", "composition strategy failed", "composition strategy rejected", "overlay assignment failed", "plane allocation failed", "falling back to client composition"],
    "link_training_fail": ["DP link training failed", "DisplayPort link training failed", "eDP link training failed", "link training unsuccessful", "clock recovery failed", "channel equalization failed", "HDMI link lost", "DP sink down", "link training timeout", "link training failure"],
    "te_timeout": ["TE signal timeout", "TE irq timeout", "no TE from panel", "TE not received", "missing tearing effect signal", "wait for TE timed out", "wait for vblank timed out", "frame done wait timeout", "pp done wait timeout", "TE check failed", "panel not responding"],
    "pcm_xrun": ["underrun on pcm", "xrun on pcm", "overrun on pcm", "XRUN detected", "underrun detected", "playback underrun", "capture overrun", "mixer thread underrun", "mixer thread starved", "frames of silence written", "write blocked"],
    "route_set_fail": ["failed to set audio route", "could not set audio route", "setParameters routing failed", "device switch failed", "path switch failed", "mixer path apply failed", "mixer path update failed", "createAudioPatch failed", "createAudioPatch rejected"],
    "dsp_timeout": ["DSP did not respond", "ADSP IPC timeout", "audio DSP command timeout", "abox IPC timeout", "wait for DSP ack timed out", "wait for DSP response timed out", "offload command to DSP timed out", "DSP boot timeout", "DSP firmware load timeout"],
    "codec_reg_fail": ["ASoC: failed to write register", "unable to write register", "regmap write failed", "register read error", "codec i2c error", "codec spi failure", "amp not responding", "amp init failed", "snd_soc_component_update_bits failed"],
    "stream_open_fail": ["cannot open output stream", "failed to open input stream", "unable to open output stream", "pcm_open failed", "pcm_open error", "openOutput failed", "adev_open_output_stream failed", "adev_open_input_stream error", "AudioTrack init failed", "AudioRecord init failed"],
    "offload_stall": ["offload playback stalled", "offload stream stalled", "compress offload: no drain progress", "no write progress", "offload thread stuck", "compress thread blocked", "A2DP stall", "A2DP stalled", "offload output not consuming data", "direct output not consuming data"],
}
UNITS = {
    "frame_drop": ["frames", "buffers"], "csi_crc_error": ["packets", "lines", "frames"], "af_converge_timeout": ["frames"],
    "bitstream_error": ["macroblocks", "CTUs", "blocks", "slices", "NAL units", "frames", "units"],
    "encoder_frame_drop": ["frames", "buffers"], "output_buffer_timeout": ["inputs", "frames"],
    "vsync_missed": ["vsyncs", "frames", "vsync periods"], "panel_underrun": ["events", "interrupts", "occurrences", "lines"],
    "hwc_validate_fail": ["layers"], "link_training_fail": ["attempts", "retries", "tries"], "pcm_xrun": ["frames"], "offload_stall": ["bytes"],
}
PHRASES = {
    "code": ["{code_p}"],
    "ms": ["{ms_p}", "after {ms_p}", "in {ms_p}", "timeout={ms}ms", "waited {ms_p}", "elapsed {ms}ms", "t={ms}ms"],
    "n": ["{n} {unit}", "count={n}", "{unit}={n}", "cnt {n}", "{n} {unit} affected"],
    "res": ["{res}", "mode {res}", "size {res}", "res={res}", "{res} stream"],
    "fps": ["{fps_p}"],
    "codec": ["{codec}", "codec={codec}", "video/{codec}", "{codec} stream", "mime video/{codec}"],
    "dev": ["on {dev}", "{dev}:", "dev={dev}", "({dev})", "device {dev}", "for {dev}"],
}
DEV_NOUN = {"camera": "sensor", "display": "panel", "audio": "pcm", "codec": "device"}
FILLERS = ["detected", "reported", "aborting", "retrying", "giving up", "recovering", "see dump", "state=0x{hex2}", "id={id}",
           "session {int1}", "instance {int1}", "line {id}", "seq {id}", "ctx 0x{hex4}", "pid {id}"]
SEPARATORS = [", ", ", ", " ", "; ", " - ", " | "]


def event_fields(evt: str) -> list[str]:
    """Record slots an event is ever logged with, read off its training templates."""
    found = set()
    for t in E[evt]["train"]:
        found |= set(_SLOT.findall(t.replace("{code_p}", "{code}").replace("{fps_p}", "{fps}").replace("{ms_p}", "{ms}").replace("{res_fps}", "{res}{fps}")))
    return [f for f in RECORD_SLOTS if f in found]



@dataclass
class Sample:
    text: str
    record: dict
    meta: dict = field(default_factory=dict)


def _logint(rng, lo, hi):
    return int(round(math.exp(rng.uniform(math.log(lo), math.log(hi)))))


class Generator:
    """Deterministic for a given seed."""

    def __init__(self, seed: int = 0, compose: bool = True):
        self.rng = random.Random(seed)
        self.compose = compose
        self.pool = "ood"

    # ---- low-level value rendering -----------------------------------
    def _expand(self, t: str) -> str:
        while True:
            m = _ALT.search(t)
            if not m:
                return t
            t = t[: m.start()] + self.rng.choice(m.group(1).split("|")) + t[m.end():]

    def _value(self, slot: str, sub: str, ood: bool) -> str:
        r = self.rng
        if slot == "dev":
            fam = sub if DEVICES[sub]["train"] else "camera"
            if ood and r.random() < 0.5:  # a name the model cannot have seen
                return r.choice(FINAL_MAKERS[fam])(r) if self.pool == "final" else r.choice(DEVICES[fam]["ood"])
            while True:  # otherwise a fresh instance of a known family: names are sampled, like numbers
                d = r.choice(DEV_MAKERS[fam])(r)
                if d not in HELD_OUT_DEVICES:
                    return d
        if slot == "code":
            x = r.random()
            if x < 0.5:
                return str(r.choice(ERRNOS))
            if x < 0.78:
                return "0x8" + "".join(r.choice("0123456789abcdef") for _ in range(7))
            return str(-r.randint(1, 255))
        if slot == "res":
            w, h = r.choice(RESOLUTIONS) if r.random() < 0.8 else (r.randrange(320, 9000, 16), r.randrange(240, 7000, 8))
            return r.choices([f"{w}x{h}", f"{w} x {h}", f"{w}X{h}"], [0.85, 0.1, 0.05])[0]
        if slot == "fps":
            return str(r.choice(FPS))
        if slot == "ms":
            return str(_logint(r, 5, 60000))
        if slot == "n":
            return str(_logint(r, 1, 5000))
        if slot == "codec":
            return r.choice(CODECS)
        if slot == "id":
            return str(r.randint(1, 99999))
        if slot == "int1":
            return str(r.randint(0, 7))
        if slot == "hex2":
            return "".join(r.choice("0123456789abcdef") for _ in range(2))
        if slot == "hex4":
            return "".join(r.choice("0123456789abcdef") for _ in range(4))
        raise KeyError(slot)

    def _message(self, template: str, sub: str, ood: bool) -> tuple[list[tuple[str, bool]], dict]:
        """Render a template to [(text, is_value_span)] segments plus the record fields it carries."""
        r = self.rng
        t = self._expand(template)
        # phrase-level slots expand to wording around a value slot
        t = t.replace("{code_p}", r.choice(CODE_P_OOD if ood and r.random() < 0.4 else CODE_P))
        t = t.replace("{fps_p}", r.choice(FPS_P_DISP if sub == "display" else FPS_P))
        t = t.replace("{ms_p}", r.choice(MS_P_OOD if ood and r.random() < 0.3 else MS_P))
        t = t.replace("{res_fps}", r.choice(RES_FPS))
        t = t.replace("((", "(").replace("))", ")")
        segs, fields, pos = [], {}, 0
        for m in _SLOT.finditer(t):
            if m.start() > pos:
                segs.append((t[pos:m.start()], False))
            slot = m.group(1)
            v = self._value(slot, sub, ood)
            if slot in RECORD_SLOTS:
                assert slot not in fields, f"slot {slot} twice in {template!r}"
                fields[slot] = "".join(v.split())
                segs.append((v, True))
            else:
                segs.append((v, False))
            pos = m.end()
        if pos < len(t):
            segs.append((t[pos:], False))
        return segs, fields

    def _random_tag(self, kernel: bool) -> str:
        """A made-up component name.

        Iteration 2 copied seen component names 99.7% of the time and held-out ones 13%: with ~17 names in
        training the model had memorised a closed set instead of learning to copy the header slot.  A third of
        training samples now carry a random name, which also stops the name from giving the subsystem away.
        """
        r = self.rng
        while True:
            if r.random() < (0.75 if kernel else 0.25):
                parts = ["".join(r.choice("abcdefghijklmnopqrstuvwxyz") for _ in range(r.randint(2, 5))) + (str(r.randint(0, 9)) if r.random() < 0.2 else "")
                         for _ in range(r.choice([1, 2, 2]))]
                t = r.choice("-_-").join(parts)
            else:
                t = "".join(r.sample(TAG_WORDS, r.choice([1, 1, 2]))) + (str(r.randint(2, 9)) if r.random() < 0.15 else "") + r.choice(TAG_SUFFIX + [""])
                if r.random() < 0.12:
                    t += "-" + r.choice(TAG_SUFFIX)
            if len(t) >= 3 and t not in HELD_OUT_TAGS:
                return t

    def _compose(self, evt: str) -> str:
        """Build a message template from shuffled fragments (see the note above CUES)."""
        r = self.rng
        sub = E[evt]["sub"]
        fields = [f for f in event_fields(evt) if r.random() < 0.7]
        parts = []
        if "res" in fields and "fps" in fields and r.random() < 0.5:
            fields = [f for f in fields if f not in ("res", "fps")]
            parts.append("{res_fps}")
        for f in fields:
            ph = r.choice(PHRASES[f])
            if f == "dev" and r.random() < 0.3:
                ph = DEV_NOUN[sub] + " {dev}"
            parts.append(ph.replace("{unit}", r.choice(UNITS.get(evt, ["times"]))))
        parts += r.sample(FILLERS, r.choices([0, 1, 2], [0.5, 0.35, 0.15])[0])
        r.shuffle(parts)
        cue = r.choice(CUES[evt]).split()
        if len(cue) >= 3 and r.random() < 0.2:  # partial cue: each content word should carry signal on its own
            del cue[r.randrange(len(cue))]
        parts.insert(0 if r.random() < 0.6 else r.randint(0, len(parts)), " ".join(cue))
        sep = r.choice(SEPARATORS)
        return sep.join(parts)

    # ---- noise ---------------------------------------------------------
    def _noisy(self, segs):
        r = self.rng
        out = []
        for text, is_val in segs:
            if not is_val:
                words = re.split(r"(\s+)", text)
                for i, w in enumerate(words):
                    if w.isalpha() and len(w) >= 5 and w.islower():
                        x = r.random()
                        if x < 0.12:  # transposition
                            j = r.randint(1, len(w) - 3)
                            words[i] = w[:j] + w[j + 1] + w[j] + w[j + 2:]
                        elif x < 0.18:  # deletion
                            j = r.randint(1, len(w) - 2)
                            words[i] = w[:j] + w[j + 1:]
                        elif x < 0.26:  # shouting
                            words[i] = w.upper()
                text = "".join(words)
            out.append((text, is_val))
        return out

    # ---- line formats ---------------------------------------------------
    def _ts_logcat(self):
        r = self.rng
        return f"{r.randint(1,12):02d}-{r.randint(1,28):02d} {r.randint(0,23):02d}:{r.randint(0,59):02d}:{r.randint(0,59):02d}.{r.randint(0,999):03d}"

    def _ts_kernel(self):
        r = self.rng
        return f"[{r.randint(0, 99999):5d}.{r.randint(0, 999999):06d}]"

    def _distractor(self, fmt: str) -> str:
        r = self.rng
        if fmt == "kernel":
            lvl, tag, t = r.choice(DISTRACT_KERNEL)
            segs, _ = self._message(t, "camera", False)
            return f"<{lvl}>{self._ts_kernel()} {tag}: " + "".join(s for s, _ in segs)
        lvl, tag, t = r.choice(DISTRACT_LOGCAT)
        segs, _ = self._message(t, "camera", False)
        msg = "".join(s for s, _ in segs)
        if fmt == "brief":
            return f"{lvl}/{tag}({r.randint(300, 32000):5d}): {msg}"
        return f"{self._ts_logcat()} {r.randint(300, 32000):5d} {r.randint(300, 32000):5d} {lvl} {tag}: {msg}"

    def unrelated(self, pool: str = "train", fmt: str | None = None) -> str:
        """One warning/error line from a component outside the model's subsystems (never an incident)."""
        r = self.rng
        fmt = fmt or r.choices(["threadtime", "brief", "kernel"], [0.55, 0.15, 0.3])[0]
        tag, t = r.choice(UNRELATED[pool]["kernel" if fmt == "kernel" else "user"])
        segs, _ = self._message(t, "camera", False)
        msg = "".join(x for x, _ in segs)
        sev = r.choices(["fatal", "error", "warn"], [1, 5, 4])[0]
        if fmt == "kernel":
            return f"<{SEV_KERNEL[sev]}>{self._ts_kernel()} {tag}: {msg}"
        if fmt == "brief":
            return f"{SEV_LOGCAT[sev]}/{tag}({r.randint(300, 32000):5d}): {msg}"
        return f"{self._ts_logcat()} {r.randint(300, 32000):5d} {r.randint(300, 32000):5d} {SEV_LOGCAT[sev]} {tag}: {msg}"

    def single(self, events: list[str], ood: bool = False, pool: str = "ood", fmt: str | None = None) -> Sample:
        """One incident as a single log line: no distractors, no ticket layout.  What log-file mining feeds the model."""
        while True:
            s = self.sample(events, ood=ood, pool=pool)
            if s.meta["fmt"] != "ticket" and (fmt is None or s.meta["fmt"] == fmt):
                return Sample(s.meta["line"], s.record, {**s.meta, "distractors": 0})

    def log_file(self, n_lines: int = 400, events: list[str] | None = None, pool: str = "final", unrelated_pool: str = "held",
                 p_incident: float = 0.1, p_unrelated: float = 0.15) -> tuple[str, list[dict]]:
        """A synthetic logcat excerpt with timestamps in order: chatter, unrelated errors and labelled incidents.

        Returns (text, truth) where truth lists {"line": 1-based line number, "record": gold record}.
        """
        r = self.rng
        events = events or events_of(*BASE_SUBS)
        month, day, t = r.randint(1, 12), r.randint(1, 28), r.randint(0, 80000) * 1000
        lines, truth = [], []
        for i in range(n_lines):
            t += r.randint(1, 900)
            x = r.random()
            if x < p_incident:
                s = self.single(events, ood=True, pool=pool, fmt="threadtime")
                line = s.text
                truth.append({"line": i + 1, "record": s.record})
            elif x < p_incident + p_unrelated:
                line = self.unrelated(unrelated_pool, "threadtime")
            else:
                line = self._distractor("threadtime")
            ts = f"{month:02d}-{day:02d} {t // 3600000 % 24:02d}:{t // 60000 % 60:02d}:{t // 1000 % 60:02d}.{t % 1000:03d}"
            lines.append(ts + line[18:])
        return "\n".join(lines), truth

    # ---- public ---------------------------------------------------------
    def sample(self, events: list[str], ood: bool = False, noisy: bool = False, pool: str = "ood") -> Sample:
        r = self.rng
        evt = r.choice(events)
        spec = E[evt]
        sub = spec["sub"]
        self.pool = pool
        templates = spec[pool] if ood else spec["train"]
        ti = r.randrange(len(templates))
        composed = self.compose and not ood and r.random() < 0.5
        segs, fields = self._message(self._compose(evt) if composed else templates[ti], sub, ood)
        if noisy:
            segs = self._noisy(segs)
        msg = "".join(s for s, _ in segs)
        sev = r.choices(["fatal", "error", "warn"], spec["sev"])[0]
        fmt = r.choices(["threadtime", "brief", "kernel", "ticket"], [0.4, 0.15, 0.25, 0.2])[0]
        tags = TAGS[sub]
        use_ood_tag = ood and r.random() < 0.3
        held_out_tags = FINAL_TAGS[sub] if pool == "final" else tags["ood"]
        random_tag = not ood and r.random() < 0.35
        n_dis = 0
        if fmt == "kernel":
            comp = self._random_tag(True) if random_tag else r.choice(held_out_tags if use_ood_tag else tags["kernel"])
            inst = r.choice(["", "", f" {r.randint(10000000, 19999999):x}.{r.choice(['codec','dsi','decon','csis','i2s','sensor'])}", f" {r.randint(0,9)}-00{r.randint(10,99)}"])
            line = f"<{SEV_KERNEL[sev]}>{self._ts_kernel()} {comp}{inst}: {msg}"
        elif fmt == "ticket":
            comp = self._random_tag(r.random() < 0.4) if random_tag else r.choice(held_out_tags if use_ood_tag else tags["user"] + tags["kernel"])
            tid = f"{r.choice(['MM', 'CAM', 'DISP', 'VID', 'AUD', 'BSP'])}-{r.randint(100, 99999)}"
            sv = r.choice(SEV_TICKET[sev])
            scen, tail = r.choice(SCENARIOS), r.choice(TAILS)
            v = r.randrange(4) if ood and r.random() < 0.25 else r.randrange(3)
            if v == 0:
                line = f"{tid} | Severity: {sv} | Component: {comp} | {scen} {msg}.{tail}"
            elif v == 1:
                line = f"[{sv}][{comp}] {scen} {msg}.{tail}"
            elif v == 2:
                line = f"Issue {tid} ({sv}) in {comp}: {msg}.{tail}"
            else:  # held-out layout
                line = f"{comp} / {sv} / {msg} (reported as {tid})"
        else:
            comp = self._random_tag(False) if random_tag else r.choice(held_out_tags if use_ood_tag else tags["user"])
            lv = SEV_LOGCAT[sev]
            if fmt == "brief":
                line = f"{lv}/{comp}({r.randint(300, 32000):5d}): {msg}"
            else:
                pad = r.choice([0, 0, 8])
                line = f"{self._ts_logcat()} {r.randint(300, 32000):5d} {r.randint(300, 32000):5d} {lv} {comp:<{pad}}: {msg}"
        lines = [line]
        if fmt != "ticket":
            n_dis = r.randint(2, 4) if noisy else r.choices([0, 1, 2, 3, 4], [0.35, 0.3, 0.2, 0.1, 0.05])[0]
            for _ in range(n_dis):
                d = self._distractor(fmt)
                lines.insert(r.randint(0, len(lines)), d)
        record = {"sub": sub, "sev": sev, "comp": comp, "evt": evt, **fields}
        meta = {"sub": sub, "evt": evt, "fmt": fmt, "template": f"{evt}/composed" if composed else f"{evt}/{pool if ood else 'train'}{ti}",
                "ood": ood, "noisy": noisy, "distractors": n_dis, "line": line}
        return Sample("\n".join(lines), record, meta)


def events_of(*subs: str) -> list[str]:
    return [e for e, s in E.items() if s["sub"] in subs]


BASE_SUBS = ("camera", "codec", "display")

SPLITS = {  # name -> (subsystems, n, ood, noisy, seed)
    "train": (BASE_SUBS, 9000, False, False, 1),
    "val": (BASE_SUBS, 600, False, False, 2),
    "test_id": (BASE_SUBS, 900, False, False, 3),
    "test_ood": (BASE_SUBS, 900, True, False, 4),
    "test_noisy": (BASE_SUBS, 900, False, True, 5),
    "test_fresh": (BASE_SUBS, 900, True, False, 6),
    "test_final": (BASE_SUBS, 900, True, False, 7),
    "audio_train": (("audio",), 800, False, False, 11),
    "audio_val": (("audio",), 150, False, False, 12),
    "audio_test_id": (("audio",), 300, False, False, 13),
    "audio_test_ood": (("audio",), 300, True, False, 14),
}


def build_split(name: str) -> list[Sample]:
    subs, n, ood, noisy, seed = SPLITS[name]
    g = Generator(seed)
    evs = events_of(*subs)
    pool = {"test_fresh": "fresh", "test_final": "final"}.get(name, "ood")
    out, seen = [], set()
    while len(out) < n:
        s = g.sample(evs, ood=ood, noisy=noisy, pool=pool)
        if s.text in seen:
            continue
        seen.add(s.text)
        s.meta["split"] = name
        out.append(s)
    return out


def copy_fields_are_spans(sample: Sample, tok) -> bool:
    """The dataset invariant: each copy value is a contiguous token span of the input."""
    src, _ = tok.encode(sample.text)
    for k in COPY_FIELDS:
        if k in sample.record:
            v = tok.encode_value(sample.record[k])
            if not any(src[i:i + len(v)] == v for i in range(len(src) - len(v) + 1)):
                return False
    return True
