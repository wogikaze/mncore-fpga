#!/usr/bin/env python3
"""mnhost: host tool for the nano20k board protocol (see mncore/rtl/board/PROTOCOL.md).

  python mncore/tools/host/mnhost.py ping
  python mncore/tools/host/mnhost.py info
  python mncore/tools/host/mnhost.py write TEST 0 0x10 0123456789abcdef ...
  python mncore/tools/host/mnhost.py read TEST 0 0x10 4
  python mncore/tools/host/mnhost.py run prog.asm -o prog.ndmp      # assemble3 flat/no-packer output
  python mncore/tools/host/mnhost.py run --start 0 --count 100

`run X.asm` (PROTOCOL.md section 6): RESET, the j / m words into the instruction memory (in windows of
its depth), RUN split at the d lines, d set -> WR_MEM, d get -> RD_MEM.  Only what the device implements
is used (INFO: topology and space depths; OMR 0x10 with the PE spaces); d set / d get are cut at the
implemented depth and `r` lines (DRAM data) are skipped without DRAM.  The d get values are written as
the ndmp of the official emulator's dump (mncore/tools/golden/norm_gpfn3.py): word access -> LM0W.., T
2c+k, OMR entry*4+cycle; the last d get of a location wins.
  python mncore/tools/host/mnhost.py status
  python mncore/tools/host/mnhost.py bench --bauds 1000000,2000000,3000000
  python mncore/tools/host/mnhost.py bridge reboot     # BL616 UART bridge hung: reboot the debugger chip
  python mncore/tools/host/mnhost.py hash LM0 n0c0b0m0p0 0 2048    # HASH_MEM (WP44): CRC-64 per 256 words

WP44: `run X.asm --window 4096` sends the d set / d get commands of the program in batches (between the
RUNs; the d sets merged into long writes), and `run X.asm --expect official.ndmp [--expect rust.ndmp]` on a
design with HASH_MEM (INFO capability bit 0) compares the d gets with the expected ndmp by the device's hash
of each range and only reads the ranges that match none (execute_program plan=, plan_reads).

Global options: --port COMx|auto|fake (default auto: VID:PID 0403:6010 = Tang Nano 20K BL616),
--baud (the rate the FPGA is currently using, default 1000000), --timeout seconds.
"""
from __future__ import annotations

import argparse
import collections
import os
import random
import re
import sys
import time
from dataclasses import dataclass, field

PROTO_VERSION = 1
SYNC = 0xA5

CMD = {
    "PING": 0x01, "INFO": 0x02, "WR_IMEM": 0x03, "WR_MEM": 0x04, "RD_MEM": 0x05,
    "RUN": 0x06, "STATUS": 0x07, "RESET": 0x08, "SET_BAUD": 0x09, "HASH_MEM": 0x0A,
}
# INFO capability word (offset 88; INFO is then 92 bytes or more, WP44). Designs without it send 88 bytes.
CAP_HASH = 0x01                 # HASH_MEM (0x0A) with CRC-64/GO-ISO
STATUS_NAMES = {0: "OK", 1: "E_CRC", 2: "E_CMD", 3: "E_LEN", 4: "E_BUSY", 5: "E_RANGE", 6: "E_ARG"}
REASON_NAMES = {0: "OK", 1: "E_RANGE", 2: "E_UNSUPPORTED", 3: "E_DECODE", 4: "WAIT"}

SPACES = {
    "IMEM": 0x00, "LM0": 0x01, "LM1": 0x02, "GRF0": 0x03, "GRF1": 0x04, "T": 0x05,
    "L1BM": 0x06, "L2BM": 0x07, "PDM": 0x08, "DRAM": 0x09, "TEST": 0x0F,
    "OMR": 0x10, "BAR": 0x11,       # design-specific spaces of the PE cores (mn_pe_lsu, WP14)
}
SPACE_BY_ID = {v: k for k, v in SPACES.items()}

# chip topology (MN-Core 2): 4 groups x 2 L2B x 8 L1B x 16 MAB x 4 PE
CHIP_DIMS = (("n", 4), ("c", 2), ("b", 8), ("m", 16), ("p", 4))
LOC_SHIFT = {"n": 10, "c": 9, "b": 6, "m": 2, "p": 0}
LOC_MASK = {"n": 3, "c": 1, "b": 7, "m": 15, "p": 3}

IMEM_LANES = 7                  # 448-bit entry = 7 long words
IMEM_TYPE_J = 1
IMEM_TYPE_M = 2
MASK64 = (1 << 64) - 1

BL616_VID_PID = (0x0403, 0x6010)


# ----------------------------------------------------------------------------- framing
def _crc8_table():
    t = []
    for b in range(256):
        x = b
        for _ in range(8):
            x = ((x << 1) ^ 0x07) & 0xFF if x & 0x80 else (x << 1) & 0xFF
        t.append(x)
    return t


_CRC8 = _crc8_table()


def crc8(data: bytes, crc: int = 0) -> int:
    """CRC-8/SMBUS: poly 0x07, init 0, no reflection, no final xor.  crc8(b"123456789") == 0xF4."""
    for b in data:
        crc = _CRC8[crc ^ b]
    return crc


def _crc64_table():
    t = []
    for b in range(256):
        x = b
        for _ in range(8):
            x = (x >> 1) ^ 0xD800000000000000 if x & 1 else x >> 1
        t.append(x)
    return t


_CRC64 = None
try:                                    # optional C implementation (pip package fastcrc)
    from fastcrc import crc64 as _fastcrc64
    _crc64_fast = _fastcrc64.go_iso
except Exception:                       # noqa: BLE001
    _crc64_fast = None


def crc64(data: bytes) -> int:
    """CRC-64/GO-ISO (poly x^64 + x^4 + x^3 + x + 1 reflected, init and xorout all ones): what HASH_MEM returns
    for the bytes of the long words that RD_MEM would return.  crc64(b"123456789") == 0xB90956C775A41001."""
    if _crc64_fast is not None:
        return _crc64_fast(bytes(data))
    global _CRC64
    if _CRC64 is None:
        _CRC64 = _crc64_table()
    t = _CRC64
    c = MASK64
    for b in data:
        c = t[(c ^ b) & 0xFF] ^ (c >> 8)
    return c ^ MASK64


def words_hash(words) -> int:
    """HASH_MEM of these long words: crc64 of their 8-byte little-endian forms."""
    return crc64(b"".join((w & MASK64).to_bytes(8, "little") for w in words))


def encode_frame(cmd: int, payload: bytes = b"") -> bytes:
    body = bytes([cmd, len(payload) & 0xFF, len(payload) >> 8]) + payload
    return bytes([SYNC]) + body + bytes([crc8(body)])


def loc_code(n=0, c=0, b=0, m=0, p=0) -> int:
    return (n << 10) | (c << 9) | (b << 6) | (m << 2) | p


def rd_payload(space: int, loc: int, addr: int, n: int) -> bytes:
    """The request of RD_MEM and HASH_MEM: space u8, 0 u8, loc u16, addr u32, n u16."""
    return bytes([space, 0]) + loc.to_bytes(2, "little") + addr.to_bytes(4, "little") + n.to_bytes(2, "little")


hash_payload = rd_payload


def loc_fields(code: int) -> dict:
    return {k: (code >> LOC_SHIFT[k]) & LOC_MASK[k] for k, _ in CHIP_DIMS}


def parse_loc(text: str) -> int:
    """'n0c0b0m0p1' (any subset, missing = 0) or an integer."""
    text = text.strip()
    if re.fullmatch(r"(0x[0-9a-fA-F]+|\d+)", text):
        return int(text, 0)
    f = dict.fromkeys("ncbmp", 0)
    for k, v in re.findall(r"([ncbmp])(\d+)", text):
        f[k] = int(v)
    return loc_code(**f)


def parse_space(text: str) -> int:
    t = text.strip().upper()
    if t in SPACES:
        return SPACES[t]
    return int(text, 0)


class ProtocolError(Exception):
    """Link-level failure: timeout, bad sync, bad CRC in a response."""


class DeviceError(Exception):
    """The device answered with a non-OK status."""

    def __init__(self, cmd: int, status: int, body: bytes):
        self.cmd, self.status, self.body = cmd, status, body
        name = STATUS_NAMES.get(status, f"0x{status:02x}")
        extra = f" info={int.from_bytes(body[:4], 'little')}" if len(body) >= 4 else ""
        super().__init__(f"cmd 0x{cmd:02x}: {name}{extra}")


# ----------------------------------------------------------------------------- link
def find_port() -> str:
    from serial.tools import list_ports
    cands = [p for p in list_ports.comports() if (p.vid, p.pid) == BL616_VID_PID]
    if not cands:
        raise SystemExit("no Tang Nano 20K UART found (VID:PID 0403:6010); use --port")
    # the BL616 exposes JTAG (interface A, WinUSB) and UART (interface B, COM port); prefer ...B serials
    cands.sort(key=lambda p: (not (p.serial_number or "").endswith("B"), p.device))
    return cands[0].device


class Link:
    """Frames over a serial-like object (pyserial or FakeDevice)."""

    def __init__(self, ser, verbose: bool = False):
        self.ser = ser
        self.verbose = verbose
        self.stats = {"tx_bytes": 0, "rx_bytes": 0, "retries": 0}
        self.max_len = 0            # > 0: a response longer than this is a broken frame (Device sets pbuf + 1)

    @classmethod
    def open(cls, port: str | None, baud: int, timeout: float = 1.0, verbose: bool = False):
        if port in ("fake", "fakehash"):              # fakehash: the fake with HASH_MEM (WP44)
            from fakedev import FakeDevice
            return cls(FakeDevice(hash=port == "fakehash"), verbose)
        import serial
        port = port if port and port != "auto" else find_port()
        ser = serial.Serial(port, baudrate=baud, timeout=timeout, write_timeout=10)
        if hasattr(ser, "set_buffer_size"):
            try:
                ser.set_buffer_size(rx_size=1 << 20, tx_size=1 << 18)
            except Exception:
                pass
        return cls(ser, verbose)

    @property
    def baudrate(self) -> int:
        return self.ser.baudrate

    def set_host_baud(self, baud: int):
        self.ser.baudrate = baud

    def flush_input(self, settle: float = 0.03):
        time.sleep(settle)
        self.ser.reset_input_buffer()

    def send(self, cmd: int, payload: bytes = b""):
        f = encode_frame(cmd, payload)
        if self.verbose:
            print(f"> {f[:24].hex()}{'..' if len(f) > 24 else ''} ({len(f)} B)", file=sys.stderr)
        self.ser.write(f)
        self.stats["tx_bytes"] += len(f)

    def _read_exact(self, n: int, deadline: float) -> bytes:
        buf = bytearray()
        while len(buf) < n:
            if time.monotonic() > deadline:
                raise ProtocolError(f"timeout ({len(buf)}/{n} bytes)")
            chunk = self.ser.read(n - len(buf))
            buf += chunk
        return bytes(buf)

    def recv(self, timeout: float = 2.0) -> tuple[int, bytes]:
        deadline = time.monotonic() + timeout
        skipped = 0
        while True:
            b = self._read_exact(1, deadline)
            if b[0] == SYNC:
                break
            skipped += 1
        hdr = self._read_exact(3, deadline)
        n = hdr[1] | (hdr[2] << 8)
        if self.max_len and n > self.max_len:
            # bytes were lost on the way (WP44: the BL616 bridge, rarely, under traffic in both directions):
            # report it now instead of waiting for the timeout
            raise ProtocolError(f"bad response length {n} (cmd 0x{hdr[0]:02x})")
        rest = self._read_exact(n + 1, deadline)
        self.stats["rx_bytes"] += 4 + n + 1 + skipped
        if crc8(hdr + rest[:n]) != rest[n]:
            raise ProtocolError("bad CRC in response")
        if self.verbose:
            print(f"< {hdr[0]:02x} len={n} {rest[:16].hex()}{'..' if n > 16 else ''}"
                  f"{f' (skipped {skipped})' if skipped else ''}", file=sys.stderr)
        return hdr[0], rest[:n]

    def transact(self, cmd: int, payload: bytes = b"", timeout: float = 2.0, retries: int = 2,
                 check: bool = True) -> tuple[int, bytes]:
        """Send one frame and wait for its response.  Returns (status, body)."""
        for attempt in range(retries + 1):
            try:
                self.send(cmd, payload)
                rcmd, data = self.recv(timeout)
                if rcmd != (cmd | 0x80):
                    raise ProtocolError(f"response cmd 0x{rcmd:02x} for 0x{cmd:02x}")
                if not data:
                    raise ProtocolError("empty response")
                status, body = data[0], data[1:]
                if status == 1 and attempt < retries:            # E_CRC: the request was damaged
                    raise ProtocolError("device reported E_CRC")
                if check and status != 0:
                    raise DeviceError(cmd, status, body)
                return status, body
            except ProtocolError as e:
                if attempt >= retries or cmd == CMD["RUN"]:
                    raise
                self.stats["retries"] += 1
                if self.verbose:
                    print(f"  retry after: {e}", file=sys.stderr)
                self.flush_input(0.05)                            # > device inter-byte timeout (20 ms)
        raise AssertionError("unreachable")


# ----------------------------------------------------------------------------- device
@dataclass
class Info:
    proto: int
    design_id: int
    pbuf: int
    clk_hz: int
    div_q8: int
    imem_depth: int
    topo: tuple
    flags: int
    space_depth: dict
    rxfifo: int
    txfifo: int
    caps: int = 0           # INFO offset 88 (WP44): bit 0 HASH_MEM; 0 when INFO is the 88 bytes of before

    @property
    def baud(self) -> float:
        return self.clk_hz * 256.0 / self.div_q8

    @property
    def has_hash(self) -> bool:
        return bool(self.caps & CAP_HASH)


@dataclass
class Status:
    busy: bool
    reason: int
    pc: int
    info: int
    steps: int
    crc_err: int
    frame_err: int
    overrun: int
    timeout: int
    meas: int
    div_q8: int
    probation: bool

    @property
    def reason_name(self) -> str:
        return REASON_NAMES.get(self.reason, f"0x{self.reason:02x}")


class Device:
    def __init__(self, link: Link):
        self.link = link
        self._info: Info | None = None

    # -- basic commands
    def ping(self, data: bytes = b"") -> bytes:
        _, body = self.link.transact(CMD["PING"], data)
        if body != data:
            raise ProtocolError("PING echo mismatch")
        return body

    def info(self, refresh: bool = False) -> Info:
        if self._info is None or refresh:
            _, b = self.link.transact(CMD["INFO"])
            if len(b) < 88:
                raise ProtocolError(f"INFO too short ({len(b)})")
            u16 = lambda i: int.from_bytes(b[i:i + 2], "little")
            u32 = lambda i: int.from_bytes(b[i:i + 4], "little")
            depth = {i: u32(20 + 4 * i) for i in range(16)}
            self._info = Info(proto=b[0], design_id=b[1], pbuf=u16(2), clk_hz=u32(4), div_q8=u32(8),
                              imem_depth=u16(12), topo=tuple(b[14:19]), flags=b[19],
                              space_depth={k: v for k, v in depth.items() if v},
                              rxfifo=u16(84), txfifo=u16(86), caps=u32(88) if len(b) >= 92 else 0)
            if self._info.proto != PROTO_VERSION:
                raise ProtocolError(f"protocol version {self._info.proto}, tool speaks {PROTO_VERSION}")
            self.link.max_len = max(self._info.pbuf, 128) + 1
        return self._info

    def status(self) -> Status:
        _, b = self.link.transact(CMD["STATUS"])
        u16 = lambda i: int.from_bytes(b[i:i + 2], "little")
        u32 = lambda i: int.from_bytes(b[i:i + 4], "little")
        return Status(busy=bool(b[0] & 1), reason=b[1], pc=u16(2), info=u32(4), steps=u32(8),
                      crc_err=u16(12), frame_err=u16(14), overrun=u16(16), timeout=u16(18),
                      meas=u16(20), div_q8=u32(22), probation=bool(b[26] & 1))

    def reset(self, clear_counters: bool = False):
        self.link.transact(CMD["RESET"], bytes([1]) if clear_counters else b"")

    def run(self, start: int, count: int):
        self.link.transact(CMD["RUN"], start.to_bytes(2, "little") + count.to_bytes(4, "little"))

    def wait_idle(self, timeout: float = 10.0, poll: float = 0.0) -> Status:
        deadline = time.monotonic() + timeout
        while True:
            st = self.status()
            if not st.busy:
                return st
            if time.monotonic() > deadline:
                raise ProtocolError(f"core still running after {timeout} s (pc={st.pc})")
            if poll:
                time.sleep(poll)

    # -- memory
    def _max_words(self) -> int:
        return (self.info().pbuf - 8) // 8

    def write(self, space: int, loc: int, addr: int, words, mask: int = 0xFF, window: int = 0):
        """Write long words (ints).  Splits into frames that fit the device payload buffer."""
        words = list(words)
        step = self._max_words()
        if window > 0:                    # WP44: two frames fit the receive FIFO (the rule (A) of batch)
            step = max(1, min(step, (self.info().rxfifo // 2 - 13) // 8))
        frames = []
        for i in range(0, len(words), step):
            chunk = words[i:i + step]
            pl = bytes([space, mask]) + loc.to_bytes(2, "little") + (addr + i).to_bytes(4, "little")
            pl += b"".join((w & MASK64).to_bytes(8, "little") for w in chunk)
            frames.append(pl)
        self._pipeline(CMD["WR_MEM"], frames, [1] * len(frames), window)

    def read(self, space: int, loc: int, addr: int, n: int, window: int = 0) -> list[int]:
        step = self.info().pbuf // 8
        frames, lens = [], []
        for i in range(0, n, step):
            k = min(step, n - i)
            frames.append(bytes([space, 0]) + loc.to_bytes(2, "little") + (addr + i).to_bytes(4, "little")
                          + k.to_bytes(2, "little"))
            lens.append(1 + 8 * k)
        out = []
        for body in self._pipeline(CMD["RD_MEM"], frames, lens, window):
            out += [int.from_bytes(body[j:j + 8], "little") for j in range(0, len(body), 8)]
        return out

    def write_imem(self, addr: int, entries, window: int = 0):
        """entries: 448-bit ints (see imem_entry)."""
        entries = list(entries)
        step = (self.info().pbuf - 2) // (8 * IMEM_LANES)
        if window > 0:
            step = max(1, min(step, (self.info().rxfifo // 2 - 7) // (8 * IMEM_LANES)))
        frames = []
        for i in range(0, len(entries), step):
            pl = (addr + i).to_bytes(2, "little")
            for e in entries[i:i + step]:
                pl += b"".join(((e >> (64 * k)) & MASK64).to_bytes(8, "little") for k in range(IMEM_LANES))
            frames.append(pl)
        self._pipeline(CMD["WR_IMEM"], frames, [1] * len(frames), window)

    def _pipeline(self, cmd: int, frames: list[bytes], resp_lens: list[int], window: int) -> list[bytes]:
        """Send several frames before reading their responses (window > 0), or stop-and-wait (window = 0).

        WP43 let a frame go out while either (A) the request bytes in flight fit the FPGA receive FIFO or
        (B) the response bytes in flight fit its transmit FIFO. (B) holds only while the FPGA works through
        its receive FIFO at line rate; a write that waits (e.g. for the clear after RESET) or a slow command
        can then overflow the FIFO. WP44: only (A), with the response bytes in flight <= `window` (the BL616
        bridge drops FPGA->host data when more than about 8 KB is queued, WP-04): Device.batch. write() and
        write_imem() use frames of half the receive FIFO with window > 0, so that two are in flight."""
        return self.batch([(cmd, f, rl) for f, rl in zip(frames, resp_lens)], window)

    # -- WP44: hashes and mixed batches
    def hash(self, space: int, loc: int, addr: int, n: int, window: int = 0) -> list[int]:
        """HASH_MEM: the CRC-64 (crc64) of each piece of up to pbuf / 8 long words of the range."""
        reqs = [(CMD["HASH_MEM"], hash_payload(space, loc, addr + i, min(self.info().pbuf // 8, n - i)), 9)
                for i in range(0, n, self.info().pbuf // 8)]
        return [int.from_bytes(b, "little") for b in self.batch(reqs, window)]

    def batch(self, reqs: list, window: int = 4096) -> list[bytes]:
        """Several requests (cmd, payload, response length) of any kind (WR_MEM, WR_IMEM, RD_MEM, HASH_MEM:
        not RUN) in order; returns the response bodies (each status OK, else DeviceError).

        window > 0: a request goes out while the request bytes in flight fit the FPGA receive FIFO
        (PROTOCOL.md section 7 (A): the FIFO can never overflow however slowly the device works through them,
        e.g. the hashes, or a write that waits for the clear after RESET) and the response bytes in flight
        stay <= window (the BL616 bridge).  window = 0: one at a time.  After a link error or E_CRC the whole
        batch is sent again one at a time (every request here is idempotent)."""
        if window <= 0 or len(reqs) <= 1:
            return [self.link.transact(c, p)[1] for c, p, _ in reqs]
        inf = self.info()
        bodies: list[bytes] = []
        inflight: collections.deque = collections.deque()      # (cmd, request bytes, response bytes)
        q = s = nxt = 0
        try:
            while len(bodies) < len(reqs):
                while nxt < len(reqs):
                    c, p, rl = reqs[nxt]
                    rq, rs = len(p) + 5, rl + 5
                    if inflight and (q + rq > inf.rxfifo or s + rs > window):
                        break
                    self.link.send(c, p)
                    inflight.append((c, rq, rs))
                    q += rq
                    s += rs
                    nxt += 1
                c, rq, rs = inflight[0]
                rcmd, data = self.link.recv(timeout=2.0 + 0.0002 * s)
                if rcmd != (c | 0x80) or not data:
                    raise ProtocolError(f"unexpected response 0x{rcmd:02x} in a batch (0x{c:02x})")
                if data[0] != 0:
                    raise DeviceError(c, data[0], data[1:])
                bodies.append(data[1:])
                inflight.popleft()
                q -= rq
                s -= rs
        except (ProtocolError, DeviceError) as e:
            if isinstance(e, DeviceError) and e.status != 1:
                raise
            self.link.stats["retries"] += 1
            head = f"0x{inflight[0][0]:02x}" if inflight else "-"
            self.link.stats["last_error"] = (f"batch: {e} (request {len(bodies) + 1} of {len(reqs)}, cmd {head}, "
                                             f"{len(inflight)} in flight)")
            if self.link.verbose:
                print(f"  batch fallback: {e}", file=sys.stderr)
            self.link.flush_input(0.3)        # the requests still queued in the device answer meanwhile
            return [self.link.transact(c, p)[1] for c, p, _ in reqs]
        return bodies

    # -- baud rate
    # The STATUS request ends with its CRC byte 0x16; in that byte the last 0->1 edge is the start of the
    # stop bit, 9 bit times after the start edge.  STATUS.meas therefore measures 9 of the host's bits.
    STATUS_CRC_RISE_BITS = 9

    def measure_host_bit(self, n: int = 16) -> float:
        """Average bit period of the host -> FPGA direction, in FPGA clocks."""
        assert crc8(bytes([CMD["STATUS"], 0, 0])) == 0x16
        ms = [self.status().meas for _ in range(n)]
        return sum(ms) / len(ms) / self.STATUS_CRC_RISE_BITS

    def _switch(self, div: int, host_baud: int, verify_bytes: int):
        old = self.link.baudrate
        self.link.transact(CMD["SET_BAUD"], div.to_bytes(4, "little"))
        time.sleep(0.002)                      # let the OK response leave before re-clocking the host
        self.link.set_host_baud(host_baud)
        try:
            self.link.flush_input(0.01)
            data = bytes(random.getrandbits(8) for _ in range(verify_bytes))
            self.ping(data)                    # first good frame commits the new rate on the device
        except (ProtocolError, DeviceError):
            self.link.set_host_baud(old)
            time.sleep(1.5)                    # device reverts after its probation time (1 s)
            self.link.flush_input()
            self.ping()
            raise ProtocolError(f"{host_baud} baud (div {div / 256:.3f}) did not work; reverted to {old}")
        self._info = None

    def set_baud(self, baud: int, verify_bytes: int = 256, calibrate: bool = True) -> float:
        """Switch device and host to `baud`; returns the FPGA's rate.  Reverts on failure.

        calibrate: measure the bridge's real bit period (STATUS.meas) and, when it differs from the nominal
        rate by more than 0.3 %, retune the FPGA divider to it (the BL616 only makes some rates exactly)."""
        clk = self.info().clk_hz
        div = round(clk * 256 / baud)
        self._switch(div, baud, verify_bytes)
        if calibrate:
            bit = self.measure_host_bit()
            cal = round(bit * 256)
            if abs(cal - div) > 0.003 * div:
                self._switch(cal, baud, verify_bytes)
                div = cal
        return clk * 256.0 / div


# ----------------------------------------------------------------------------- .asm programs
def imem_entry(kind: str, word: int) -> int:
    t = IMEM_TYPE_J if kind == "j" else IMEM_TYPE_M
    return (t << 446) | word


@dataclass
class DOp:
    op: str                 # "set" or "get"
    space: str              # LM0 LM1 GRF0 GRF1 T OMR L1BM L2BM PDM DRAM
    width: str              # "w" (32-bit word), "l" (long), "ll" (2 long words)
    addr: int               # as written: word address for r/s/m/n, entry for omr, long-word address otherwise
    loc: dict               # specified fields only, e.g. {"n": 0, "c": 0}
    count: int
    payload: list = field(default_factory=list)   # long words (set)
    text: str = ""
    dtype: str = ""         # d get dtype: "", "d", "f" or "h" (a word access d get needs one, WP20)


@dataclass
class AsmProgram:
    entries: list = field(default_factory=list)  # 448-bit IMEM entries in program order
    events: list = field(default_factory=list)   # (position in entries, DOp)
    rlines: list = field(default_factory=list)   # `r` lines (DRAM initial data, contract 06 section 2)


MEM_LETTER = {"r": "GRF0", "s": "GRF1", "m": "LM0", "n": "LM1", "t": "T", "b": "L1BM", "c": "L2BM",
              "p": "PDM", "d": "DRAM"}
SPACE_LEVEL = {"LM0": 5, "LM1": 5, "GRF0": 5, "GRF1": 5, "T": 5, "OMR": 5, "L1BM": 3, "L2BM": 2, "PDM": 1,
               "DRAM": 1}
PE_WORD_SPACES = ("LM0", "LM1", "GRF0", "GRF1")
MEM_RE = re.compile(r"^\$(ll|l)?(omr|[rsmntbcpd])(\d*)((?:[ncbmp]\d+)*)$")
D_RE = re.compile(r"^d\s+(set|get)([dfh]?)\s+(\S+)\s+(\d+)\s*(.*)$")


def parse_payload(text: str) -> list[int]:
    """SDM 3.4.4 payload: 16-digit hex groups, or l / s / h sugar."""
    text = text.replace(" ", "")
    if not text:
        return []
    if re.fullmatch(r"[0-9a-fA-F]+", text):
        if len(text) % 16:
            raise ValueError(f"payload length {len(text)} is not a multiple of 16 hex digits")
        return [int(text[i:i + 16], 16) for i in range(0, len(text), 16)]
    out = []
    for kind, body in re.findall(r"([lsh])([0-9a-fA-F_]+)", text):
        parts = [int(x, 16) for x in body.split("_")]
        if kind == "l":
            out.append(parts[0])
        elif kind == "s":
            out.append((parts[0] << 32) | parts[1])
        else:
            out.append((parts[0] << 48) | (parts[1] << 32) | (parts[2] << 16) | parts[3])
    return out


def parse_dline(line: str) -> DOp:
    body = line.split("#", 1)[0].strip()
    m = D_RE.match(body)
    if not m:
        raise ValueError(f"cannot parse: {line}")
    op, dtype, mem, cnt, rest = m.groups()
    mm = MEM_RE.match(mem)
    if not mm:
        raise ValueError(f"cannot parse memory operand {mem!r}")
    pre, letter, addr, loc = mm.groups()
    if letter == "omr":
        space, width = "OMR", "w"
    else:
        space = MEM_LETTER[letter]
        if letter in "rsmn":
            width = {None: "w", "l": "l", "ll": "ll"}[pre]
        elif letter in "tb":
            width = "ll" if pre == "ll" else "l"
        else:
            width = "l"
    d = DOp(op=op, space=space, width=width, addr=int(addr or 0),
            loc={k: int(v) for k, v in re.findall(r"([ncbmp])(\d+)", loc)}, count=int(cnt), text=body,
            dtype=dtype)
    if d.op == "set":
        if space == "OMR":
            raise ValueError(f"d set of a mask register is not supported: {line}")
        d.payload = parse_payload(rest)
        need = d.count * (2 if width == "ll" else 1)
        if len(d.payload) != need:
            raise ValueError(f"payload has {len(d.payload)} long words, expected {need}: {line}")
    return d


def parse_rline(line: str) -> DOp:
    """An `r` line (DRAM data, contract 06 section 2: `r <group> <addr hex> <count hex> <long words>`)
    as a d set of the DRAM of group <group> (WP37: WR_MEM of space 9)."""
    body = line.split("#", 1)[0].strip()
    f = body.split()
    if len(f) != 5:
        raise ValueError(f"cannot parse r line: {line}")
    n = int(f[3], 16)
    if len(f[4]) != 16 * n:
        raise ValueError(f"r line payload is not {n} long words: {line}")
    payload = [int(f[4][16 * i:16 * i + 16], 16) for i in range(n)]
    return DOp(op="set", space="DRAM", width="l", addr=int(f[2], 16), loc={"n": int(f[1])}, count=n,
               payload=payload, text=body)


def parse_asm(text: str) -> AsmProgram:
    prog = AsmProgram()
    for ln, raw in enumerate(text.splitlines(), 1):
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        tag = line[0]
        if tag in "jm" and len(line) > 2 and line[1] == " ":
            bits = line[2:].strip()
            want = 426 if tag == "j" else 82
            if len(bits) != want or set(bits) - {"0", "1"}:
                raise ValueError(f"line {ln}: {tag} word must be {want} binary digits")
            prog.entries.append(imem_entry(tag, int(bits, 2)))
        elif tag == "d":
            prog.events.append((len(prog.entries), parse_dline(line)))
        elif tag == "r" and len(line) > 2 and line[1] == " ":
            prog.rlines.append(line)       # DRAM data (assemble3 echoes the .vsm data lines)
            op = parse_rline(line)
            pos = len(prog.entries)
            prev = prog.events[-1] if prog.events else None
            # consecutive r lines at the same place that continue the previous one's addresses become one
            # DRAM write (one WR_MEM pipeline instead of a command per line; programs have up to 2**17)
            if (prev is not None and prev[0] == pos and prev[1].text.startswith("r ") and
                    prev[1].loc == op.loc and prev[1].addr + prev[1].count == op.addr):
                prev[1].payload.extend(op.payload)
                prev[1].count += op.count
            else:
                prog.events.append((pos, op))
        elif tag in "iq":
            raise ValueError(f"line {ln}: '{tag}' words are not supported (use --instruction-mode flat "
                             f"--disable-packer)")
        else:
            raise ValueError(f"line {ln}: unknown line type {line[:20]!r}")
    return prog


@dataclass
class Topology:
    counts: tuple = (1, 1, 1, 1, 1)     # implemented n, c, b, m, p (from 0 in each dimension)

    def locations(self, space: str, spec: dict):
        level = SPACE_LEVEL[space]
        ranges = []
        for (k, _), cnt in list(zip(CHIP_DIMS, self.counts))[:level]:
            if k in spec:
                ranges.append([spec[k]] if spec[k] < cnt else [])
            else:
                ranges.append(range(cnt))
        out = [{}]
        for (k, _), r in zip(CHIP_DIMS, ranges):
            out = [dict(d, **{k: v}) for d in out for v in r]
        return out


def loc_text(space: str, f: dict) -> str:
    return "".join(f"{k}{f[k]}" for k, _ in CHIP_DIMS[:SPACE_LEVEL[space]])


class SpaceMap:
    """Maps (space, loc, long-word addr) to a device request and tells the implemented depth of a
    space (long words; OMR: entries).  Identity for a real core; the depths come from INFO, and the
    design-specific OMR space (0x10, 16 entries, mn_pe_lsu) exists wherever the PE spaces do."""

    def __init__(self, info: Info | None = None):
        self.info = info

    def depth(self, space: str) -> int:
        if self.info is None:
            return 1 << 23
        if space == "OMR":
            return 16 if self.info.space_depth.get(SPACES["T"], 0) else 0
        return self.info.space_depth.get(SPACES[space], 0)

    def target(self, space: str, f: dict, lw: int) -> tuple[int, int, int]:
        return SPACES[space], loc_code(**f), lw


class TestSpaceMap(SpaceMap):
    """Board-test smoke test: every space lives in a window of the TEST memory (single location)."""
    BASE = {"LM0": 0, "LM1": 1024, "GRF0": 2048, "GRF1": 2560, "T": 3072, "L1BM": 3584, "L2BM": 4608,
            "PDM": 6144, "DRAM": 7168}
    SIZE = {"LM0": 1024, "LM1": 1024, "GRF0": 512, "GRF1": 512, "T": 512, "L1BM": 1024, "L2BM": 1536,
            "PDM": 1024, "DRAM": 1024}

    def depth(self, space):
        return self.SIZE.get(space, 0)

    def target(self, space, f, lw):
        return SPACES["TEST"], 0, self.BASE[space] + lw


def long_words(d: DOp) -> list[tuple[int, int, int]]:
    """(long-word address, value, byte mask) for each long word touched by a d set / d get.

    For d get the value/mask fields are unused (value 0, mask 0xFF)."""
    out = []
    if d.space == "OMR":
        for i in range(d.count):
            out.append((d.addr + i, 0, 0xFF))
    elif d.space == "T":
        # T: 4 cycles x 2 long words; long-word index = 2 * cycle + half (half 0 = MSB side)
        for i in range(d.count):
            c = (d.addr + i) % 4
            if d.width == "ll":
                out.append((2 * c, d.payload[2 * i] if d.payload else 0, 0xFF))
                out.append((2 * c + 1, d.payload[2 * i + 1] if d.payload else 0, 0xFF))
            else:
                out.append((2 * c, d.payload[i] if d.payload else 0, 0xFF))
    elif d.width == "w":
        # 32-bit words: word w is the MSB half of long word w//2 when w is even (SDM 3.4.4 example 3)
        for i in range(d.count):
            w = d.addr + i
            v = (d.payload[i] >> 32) if d.payload else 0
            out.append((w >> 1, (v << 32) if w % 2 == 0 else v, 0xF0 if w % 2 == 0 else 0x0F))
    elif d.space == "L1BM" and d.width == "ll":
        # $llb<a>: long word a + i and a + i + 4 (WP02: the emulator's two long word L1BM access)
        for i in range(d.count):
            out.append((d.addr + i, d.payload[2 * i] if d.payload else 0, 0xFF))
            out.append((d.addr + i + 4, d.payload[2 * i + 1] if d.payload else 0, 0xFF))
    else:
        per = 2 if d.width == "ll" else 1
        base = d.addr >> 1 if d.space in ("LM0", "LM1", "GRF0", "GRF1") else d.addr
        for i in range(d.count * per):
            out.append((base + i, d.payload[i] if d.payload else 0, 0xFF))
    return out


def _runs(items):
    """Group (addr, value, mask) into runs of consecutive addresses with the same mask."""
    merged: dict[int, list] = {}
    for a, v, m in items:
        if a in merged:
            ov, om = merged[a]
            bm = sum(0xFF << (8 * i) for i in range(8) if (m >> i) & 1)
            merged[a] = [(ov & ~bm) | (v & bm), om | m]
        else:
            merged[a] = [v, m]
    run = []
    for a in sorted(merged):
        v, m = merged[a]
        if run and a == run[-1][0] + 1 and m == run[-1][2]:
            run.append((a, v, m))
        else:
            if run:
                yield run
            run = [(a, v, m)]
    if run:
        yield run


def get_units(d: DOp) -> list[tuple[str, int, int | None, object]]:
    """What a d get shows, in the units of the ndmp of the official emulator's dump (norm_gpfn3, WP02):
    a list of (ndmp space, ndmp address, long word to read or None, how to take the value).

    - LM0 / LM1 / GRF0 / GRF1 word access ($m, $n, $r, $s): space LM0W..., word address, the value is
      the 32-bit word (the MSB half of long word w >> 1 when w is even, contract 06 section 4).
    - long word / 2 long word access: long word (word address >> 1) + i.
    - T: address 2 * cycle + k (k = 0 the MSB long word of the cycle).
    - OMR: address entry * 4 + cycle, the value is the 4-bit flag nibble of the cycle (bits 4c+3..4c of
      the mask register long word); $omr0 is all ones, entries 16..31 are the fixed patterns.
    - L1BM / L2BM / PDM / DRAM: long word address (as WP04 had them)."""
    out: list[tuple[str, int, int | None, object]] = []
    if d.space == "OMR":
        for e in range(d.addr, d.addr + d.count):
            for c in range(4):
                if e == 0:
                    out.append(("OMR", 4 * e + c, None, 15))
                elif e >= 16:
                    out.append(("OMR", 4 * e + c, None, 15 if (e >> (3 - c)) & 1 else 0))
                else:
                    out.append(("OMR", 4 * e + c, e, ("nib", c)))
    elif d.space == "T":
        for i in range(d.count):
            c = (d.addr + i) % 4
            for k in range(2 if d.width == "ll" else 1):
                out.append(("T", 2 * c + k, 2 * c + k, "lw"))
    elif d.space in PE_WORD_SPACES and d.width == "w":
        for i in range(d.count):
            a = d.addr + i
            out.append((d.space + "W", a, a >> 1, "hi" if a % 2 == 0 else "lo"))
    elif d.space == "L1BM" and d.width == "ll":
        # $llb<a>: long words a + i and a + i + 4 (WP02)
        for i in range(d.count):
            for a in (d.addr + i, d.addr + i + 4):
                out.append(("L1BM", a, a, "lw"))
    else:
        per = 2 if d.width == "ll" else 1
        base = d.addr >> 1 if d.space in PE_WORD_SPACES else d.addr
        for i in range(d.count * per):
            out.append((d.space, base + i, base + i, "lw"))
    return out


def _unit_value(how, w: int) -> int:
    if how == "lw":
        return w
    if how == "hi":
        return w >> 32
    if how == "lo":
        return w & 0xFFFFFFFF
    return (w >> (4 * how[1])) & 0xF            # ("nib", c)


def _addr_runs(addrs):
    """Sorted runs of consecutive integers."""
    run: list[int] = []
    for a in sorted(set(addrs)):
        if run and a == run[-1] + 1:
            run.append(a)
        else:
            if run:
                yield run
            run = [a]
    if run:
        yield run


WIDE_NDMP_SPACES = ("PDM", "DRAM")


def ndmp_line(space: str, loc: str, addr: int, val: int) -> str:
    """One ndmp line (contract 06 section 4, mncore/tools/golden/ndmp.py)."""
    width = 8 if space in WIDE_NDMP_SPACES else 4
    return f"{space} {loc} 0x{addr:0{width}x} {val & MASK64:016x}"


@dataclass
class RunResult:
    records: dict = field(default_factory=dict)  # (ndmp space, loc, addr) -> value; the last d get wins
    stop: Status | None = None                   # the failing STATUS, or None when the program ran to the end
    stop_entry: int | None = None                # program entry (word number) that stopped
    stats: dict = field(default_factory=dict)
    outcome: dict = field(default_factory=dict)  # plan mode (WP44): window -> per range: candidate index or values

    def lines(self) -> list[str]:
        return sorted(ndmp_line(s, l, a, v) for (s, l, a), v in self.records.items())


def execute_program(dev: Device, prog: AsmProgram, topo: Topology, smap: SpaceMap | None = None,
                    run_timeout: float = 30.0, log=None, window: int = 0, plan: "ReadPlan | None" = None,
                    records: bool = True, batch: bool = True) -> RunResult:
    """Execute a parsed .asm (PROTOCOL.md section 6): RESET (the core clears the PE state), IMEM load in
    windows of the device depth, RUN segments split at the d lines, d set -> WR_MEM, d get -> RD_MEM.
    The records and the stop are those of _execute_simple (below) in every mode.

    window = 0 and no plan: one request at a time (_execute_simple, the behaviour of before WP44).
    window > 0 (WP44): the requests between two RUNs go out as one batch (Device.batch): the IMEM load, the
      d set writes (merged per location into runs of consecutive long words; nothing reads in between) and
      the d get reads, which are sent after the writes before them.  batch = False keeps WP43's form
      (the frames of each d set / d get pipelined on their own).
    plan (plan_reads; WP44, on a design with HASH_MEM): the d gets of each window (the d gets between two
      RUNs / d sets, which all see the same state) become the plan's ranges: HASH_MEM of each range that the
      expected records fully determine, compared with the hashes of the plan's candidates (e.g. the official
      and the reduced Rust ndmp); a range that matches is not read, the others are read (RD_MEM).  d get
      records that a later d get replaces are not fetched.  res.outcome holds the result per range (the
      matched candidate or the values read); records = True also rebuilds res.records (rebuild_records).
      Without HASH_MEM on the device (INFO capability) the plan is ignored and everything is read."""
    if window <= 0 and plan is None:
        return _execute_simple(dev, prog, topo, smap, run_timeout, log, 0)
    if window > 0 and plan is None and not batch:
        return _execute_simple(dev, prog, topo, smap, run_timeout, log, window)
    return _Batched(dev, prog, topo, smap, run_timeout, log, window, plan, records).run()


def _execute_simple(dev: Device, prog: AsmProgram, topo: Topology, smap: SpaceMap | None = None,
                    run_timeout: float = 30.0, log=None, window: int = 0) -> RunResult:
    """Execute a parsed .asm (PROTOCOL.md section 6): RESET (the core clears the PE state), IMEM load in
    windows of the device depth, RUN segments split at the d lines, d set -> WR_MEM, d get -> RD_MEM.

    Only what the device implements is touched: locations of the INFO topology and spaces with an INFO
    depth; d set / d get are cut at that depth (dropped d set long words are counted in stats["dropped"]).
    `r` lines (DRAM data) are WR_MEM of the DRAM (space 9) of their group, at their place in the program
    (WP37); they are skipped when the device has no DRAM.  The d get values become ndmp records
    like norm_gpfn3 makes them from the emulator's dump (get_units).  A RUN that stops with an error ends
    the program: stop is its STATUS and stop_entry the program entry (window base + pc; an E_RANGE info is
    the entry number in the window, the window base is added in stats["e_range_word"]).  A RUN that stops
    with WAIT (reason 4, WP33 / WP37: a wait without a completed MV of its tag; the official emulator
    blocks there for ever) ends the RUNs and the d sets, but the later d gets still read the state, like
    the emulator's dump; stop is that STATUS (stats["wait_word"] the entry).
    window > 0 (WP43): the d set / d get frames are pipelined (Device._pipeline; mnrun uses 4096), instead of
    one request and its response at a time."""
    smap = smap or SpaceMap(dev.info())
    inf = dev.info()
    depth = inf.imem_depth
    res = RunResult(stats={"runs": 0, "steps": 0, "windows": 0, "dropped": 0, "gets": 0, "sets": 0,
                           "skipped_d": 0, "rlines": len(prog.rlines), "read_words": 0})
    dev.reset()
    blocked = [False]
    win = {"base": None}

    def load_window(base):
        chunk = prog.entries[base:base + depth]
        dev.write_imem(0, chunk)
        win["base"] = base
        res.stats["windows"] += 1

    def run_range(a, b):
        while a < b and not blocked[0]:
            if depth == 0:
                raise SystemExit("device has no instruction memory")
            if win["base"] is None or not (win["base"] <= a < win["base"] + depth):
                load_window(a)
            n = min(b, win["base"] + depth) - a
            dev.run(a - win["base"], n)
            st = dev.wait_idle(run_timeout)
            res.stats["runs"] += 1
            res.stats["steps"] += st.steps
            if st.reason == 4:
                # WAIT: the program blocks here (no more RUNs or d sets; the d gets still read)
                res.stop, res.stop_entry = st, win["base"] + st.pc
                res.stats["wait_word"] = win["base"] + st.pc
                blocked[0] = True
                return True
            if st.reason != 0:
                res.stop, res.stop_entry = st, win["base"] + st.pc
                if st.reason == 1:
                    res.stats["e_range_word"] = win["base"] + st.info
                return False
            a += n
        return True

    if prog.entries:
        load_window(0)
    pc = 0
    for pos, d in prog.events:
        if pos > pc:
            if not run_range(pc, pos):
                return res
            pc = pos
        if log:
            log(f"[{pos}] {d.text}")
        dep = smap.depth(d.space)
        locs = topo.locations(d.space, d.loc) if dep else []
        if not locs or (blocked[0] and d.op == "set"):
            if not d.text.startswith("r "):       # r lines are counted in stats["rlines"]
                res.stats["skipped_d"] += 1
            continue
        for f in locs:
            if d.op == "set":
                res.stats["sets"] += 1
                words = long_words(d)
                keep = [w for w in words if w[0] < dep]
                res.stats["dropped"] += len(words) - len(keep)
                for run in _runs(keep):
                    sp, lc, a0 = smap.target(d.space, f, run[0][0])
                    dev.write(sp, lc, a0, [v for _, v, _ in run], mask=run[0][2], window=window)
            else:
                res.stats["gets"] += 1
                units = get_units(d)
                vals: dict[int, int] = {}
                for run in _addr_runs(lw for _, _, lw, _ in units if lw is not None and lw < dep):
                    sp, lc, a0 = smap.target(d.space, f, run[0])
                    got = dev.read(sp, lc, a0, len(run), window=window)
                    res.stats["read_words"] += len(run)
                    vals.update(zip(run, got))
                lt = loc_text(d.space, f)
                for space, addr, lw, how in units:
                    if lw is None:
                        res.records[(space, lt, addr)] = how
                    elif lw in vals:
                        res.records[(space, lt, addr)] = _unit_value(how, vals[lw])
    if len(prog.entries) > pc:
        run_range(pc, len(prog.entries))
    return res


def run_program(dev: Device, prog: AsmProgram, topo: Topology, smap: SpaceMap | None = None,
                run_timeout: float = 30.0, log=None) -> tuple[list[str], Status | None]:
    """execute_program, returning (ndmp lines, failing status or None) as before."""
    r = execute_program(dev, prog, topo, smap, run_timeout, log)
    return r.lines(), r.stop


# ----------------------------------------------------------------------------- WP44: planned d get reads
PLAN_VERSION = 1
# bits of a long word that the device returns as 0 and that no record shows: an OMR entry is 16 bits
# (mn_pe_lsu / mn_vpe; the ndmp has its 4 nibbles). If a design returned other bits there, the hash would not
# match and the range would be read: slower, never wrong.
KNOWN_ZERO = {"OMR": MASK64 ^ 0xFFFF}


def _unit_mask(how) -> int:
    if how == "lw":
        return MASK64
    if how == "hi":
        return 0xFFFFFFFF00000000
    if how == "lo":
        return 0xFFFFFFFF
    return 0xF << (4 * how[1])                  # ("nib", c)


def _unit_bits(how, v: int) -> int:
    """The bits of the long word that a record of this unit shows (the inverse of _unit_value)."""
    if how == "hi":
        return (v & 0xFFFFFFFF) << 32
    if how == "lw":
        return v & MASK64
    if how == "lo":
        return v & 0xFFFFFFFF
    return (v & 0xF) << (4 * how[1])


def event_windows(prog: AsmProgram) -> list[int]:
    """The window of each event: the d gets of one window run with no RUN and no d set (or r line) between
    them, so they all see the same state (execute_program reads them together)."""
    out, wid, last_pos, last_set = [], 0, None, False
    for pos, d in prog.events:
        if pos != last_pos or last_set:
            wid += 1
        last_pos, last_set = pos, d.op == "set"
        out.append(wid)
    return out


def final_units(prog: AsmProgram, topo: Topology, depth: dict) -> dict:
    """{record key: (event index, location text, location fields, long word or None, how)}: for each record of
    execute_program (ndmp space, location, address), the d get unit that gives it its last value (the last
    d get wins; units at or past the space's depth give no record). depth: space name -> long words (INFO)."""
    fin: dict = {}
    for ei, (_, d) in enumerate(prog.events):
        if d.op != "get":
            continue
        dep = depth.get(d.space, 0)
        if not dep:
            continue
        locs = topo.locations(d.space, d.loc)
        if not locs:
            continue
        units = get_units(d)
        for f in locs:
            lt = loc_text(d.space, f)
            for space, addr, lw, how in units:
                if lw is None or lw < dep:
                    fin[(space, lt, addr)] = (ei, lt, f, lw, how)
    return fin


@dataclass
class PlanCmd:
    space: str                  # mnhost space name (LM0, ..., DRAM)
    loc: dict                   # location fields
    lt: str                     # location text
    lw0: int
    n: int
    hashes: list                # per candidate: the HASH_MEM value of its long words; [] = read the range
    names: list                 # per candidate: the sources that give these values
    values: list | None = None  # per candidate: the n long words (None in a stripped plan)


@dataclass
class ReadPlan:
    windows: dict               # window -> [PlanCmd]
    sources: list               # the source names, in the order of the candidates' preference
    stats: dict = field(default_factory=dict)

    def stripped(self) -> "ReadPlan":
        """The plan without the candidates' values (what execute_program needs)."""
        return ReadPlan({w: [PlanCmd(c.space, c.loc, c.lt, c.lw0, c.n, c.hashes, c.names) for c in cmds]
                         for w, cmds in self.windows.items()}, list(self.sources), dict(self.stats))


def plan_reads(prog: AsmProgram, topo: Topology, depth: dict, sources: list, max_n: int = 256) -> ReadPlan:
    """The plan of execute_program(plan=...) (WP44). sources: [(name, records)], records an ndmp dict
    ((space, loc, addr) -> value, e.g. ndmp.read of the official emulator's dump) in the order of preference.

    Per window and location, the long words whose records are final (final_units) are needed; a long word
    is determined by a source when that source has every one of those records and they agree (word access
    records give its halves, OMR records its 16 bits: KNOWN_ZERO). Consecutive long words that the records
    cover completely are hashed, in pieces of at most max_n (the device's RD_MEM limit), with one candidate
    per different set of values; the others are read."""
    wids = event_windows(prog)
    fin = final_units(prog, topo, depth)
    ns = len(sources)
    groups: dict = {}
    for key, (ei, lt, f, lw, how) in fin.items():
        if lw is None:
            continue
        d = prog.events[ei][1]
        g = groups.get((wids[ei], d.space, lt))
        if g is None:
            g = groups[(wids[ei], d.space, lt)] = (f, {})
        ent = g[1].get(lw)
        if ent is None:
            ent = g[1][lw] = [0, [[0, 0, False] for _ in range(ns)]]
        m = _unit_mask(how)
        ent[0] |= m
        for si in range(ns):
            v = sources[si][1].get(key)
            sv = ent[1][si]
            if v is None:
                sv[2] = True
                continue
            bits = _unit_bits(how, v)
            if (sv[0] ^ bits) & sv[1] & m:
                sv[2] = True                    # two records of the source disagree on these bits
            sv[0] |= bits
            sv[1] |= m
    windows: dict = {}
    st = {"hash_cmds": 0, "hash_words": 0, "read_cmds": 0, "read_words": 0}
    for (wid, space, lt), (f, lws) in groups.items():
        kz = KNOWN_ZERO.get(space, 0)
        cmds = windows.setdefault(wid, [])
        for run in _addr_runs(lws):
            seg: list = []
            for lw in run + [None]:
                full = lw is not None and (lws[lw][0] | kz) == MASK64
                if seg and (lw is None or full != seg_full or len(seg) == (max_n if seg_full else 1 << 30)):
                    a0, n = seg[0], len(seg)
                    hashes, names, values = [], [], []
                    if seg_full:
                        for si in range(ns):
                            vals = []
                            for a in seg:
                                e = lws[a]
                                sv = e[1][si]
                                if sv[2] or sv[1] != e[0]:
                                    break
                                vals.append(sv[0])
                            else:
                                tv = tuple(vals)
                                if tv in values:
                                    names[values.index(tv)].append(sources[si][0])
                                else:
                                    values.append(tv)
                                    names.append([sources[si][0]])
                                    hashes.append(words_hash(tv))
                    cmds.append(PlanCmd(space, f, lt, a0, n, hashes, names, values))
                    if hashes:
                        st["hash_cmds"] += 1
                        st["hash_words"] += n
                    else:
                        st["read_cmds"] += 1
                        st["read_words"] += n
                    seg = []
                if lw is not None:
                    if not seg:
                        seg_full = full
                    seg.append(lw)
    return ReadPlan(windows, [s[0] for s in sources], st)


def rebuild_records(prog: AsmProgram, topo: Topology, depth: dict, plan: ReadPlan, outcome: dict) -> dict:
    """The records of execute_program(plan=...) from its outcome and the plan with the candidates' values:
    what the full read gives (except after an error stop, where the result is the stop)."""
    fin = final_units(prog, topo, depth)
    wids = event_windows(prog)
    vals: dict = {}
    for wid, out in outcome.items():
        for cmd, r in zip(plan.windows.get(wid, []), out):
            v = cmd.values[r] if isinstance(r, int) else r
            vals.setdefault((wid, cmd.space, cmd.lt), {}).update(zip(range(cmd.lw0, cmd.lw0 + cmd.n), v))
    rec: dict = {}
    for key, (ei, lt, _f, lw, how) in fin.items():
        wid = wids[ei]
        if wid not in outcome:
            continue
        if lw is None:
            rec[key] = how
            continue
        v = vals.get((wid, prog.events[ei][1].space, lt), {}).get(lw)
        if v is not None:
            rec[key] = _unit_value(how, v)
    return rec


def space_depths(smap: SpaceMap) -> dict:
    """space name -> the depth execute_program uses (long words; OMR: entries)."""
    return {sp: smap.depth(sp) for sp in SPACE_LEVEL}


class _Batched:
    """execute_program with window > 0 or a plan (WP44): the requests between two RUNs as one batch."""

    def __init__(self, dev, prog, topo, smap, run_timeout, log, window, plan, records):
        self.dev, self.prog, self.topo, self.log = dev, prog, topo, log
        self.inf = dev.info()
        self.smap = smap or SpaceMap(self.inf)
        self.run_timeout = run_timeout
        self.window = window
        self.plan = plan if (plan is not None and self.inf.has_hash) else None
        self.want_records = records
        self.res = RunResult(stats={"runs": 0, "steps": 0, "windows": 0, "dropped": 0, "gets": 0, "sets": 0,
                                    "skipped_d": 0, "rlines": len(prog.rlines), "read_words": 0})
        if plan is not None:
            self.res.stats["hash"] = ({"cmds": 0, "words": 0, "miss": 0, "read_words": 0, "by": {}}
                                      if self.plan is not None else "unsupported")
        inf = self.inf
        self.max_w = (inf.pbuf - 8) // 8                 # long words per WR_MEM, entries per WR_IMEM, RD_MEM
        self.max_i = (inf.pbuf - 2) // (8 * IMEM_LANES)
        self.max_r = inf.pbuf // 8
        if window > 0:
            half = max(64, inf.rxfifo // 2)              # two writes fit the receive FIFO, two reads the window
            self.max_w = max(1, min(self.max_w, (half - 13) // 8))
            self.max_i = max(1, min(self.max_i, (half - 7) // (8 * IMEM_LANES)))
            self.max_r = max(1, min(self.max_r, (window // 2 - 6) // 8))
        self.wbuf: dict = {}            # (space id, loc) -> {address: [value, mask]}: the merged d set writes
        self.reqs: list = []            # other requests of the batch: (cmd, payload, response length, done)
        self.gets: list = []            # the d gets of the batch (full read): [units, location text, values]
        self.get_wid = None             # plan mode: the window whose d gets are pending
        self.blocked = False
        self.win_base = None

    # -- the batch
    def _put_write(self, sp: int, lc: int, a: int, v: int, m: int):
        d = self.wbuf.setdefault((sp, lc), {})
        e = d.get(a)
        if e is None:
            d[a] = [v, m]
        else:
            bm = sum(0xFF << (8 * i) for i in range(8) if (m >> i) & 1)
            e[0] = (e[0] & ~bm) | (v & bm)
            e[1] |= m

    def _write_reqs(self) -> list:
        out = []
        for (sp, lc), d in self.wbuf.items():
            for run in _runs((a, v, m) for a, (v, m) in d.items()):
                for i in range(0, len(run), self.max_w):
                    chunk = run[i:i + self.max_w]
                    pl = bytes([sp, chunk[0][2]]) + lc.to_bytes(2, "little") + chunk[0][0].to_bytes(4, "little")
                    pl += b"".join((v & MASK64).to_bytes(8, "little") for _, v, _ in chunk)
                    out.append((CMD["WR_MEM"], pl, 1, None))
        self.wbuf = {}
        return out

    def _read(self, sp: int, lc: int, a0: int, n: int, done):
        """Queue RD_MEM of n long words; done(list of values) after the batch."""
        parts: list = []
        k = (n + self.max_r - 1) // self.max_r

        def piece(body, parts=parts):
            parts.append(body)
            if len(parts) == k:
                done([int.from_bytes(b[j:j + 8], "little") for b in parts for j in range(0, len(b), 8)])
        for i in range(0, n, self.max_r):
            m = min(self.max_r, n - i)
            self.reqs.append((CMD["RD_MEM"], rd_payload(sp, lc, a0 + i, m), 1 + 8 * m, piece))

    def _send(self, reqs: list):
        if not reqs:
            return
        bodies = self.dev.batch([(c, p, rl) for c, p, rl, _ in reqs], self.window)
        for (_, _, _, done), body in zip(reqs, bodies):
            if done is not None:
                done(body)

    def flush(self):
        """Everything queued goes out: the merged writes, then the reads (or the planned window)."""
        reqs = self._write_reqs() + self.reqs
        self.reqs = []
        if self.plan is not None and self.get_wid is not None:
            self._send(reqs)
            self._run_plan(self.get_wid)
            self.get_wid = None
            return
        self._send(reqs)
        for units, lt, vals in self.gets:
            for space, addr, lw, how in units:
                if lw is None:
                    self.res.records[(space, lt, addr)] = how
                elif lw in vals:
                    self.res.records[(space, lt, addr)] = _unit_value(how, vals[lw])
        self.gets = []

    def _run_plan(self, wid):
        cmds = self.plan.windows.get(wid, [])
        out: list = [None] * len(cmds)
        hs = self.res.stats["hash"]
        reqs, miss = [], []
        for i, c in enumerate(cmds):
            sp, lc, a0 = self.smap.target(c.space, c.loc, c.lw0)
            if c.hashes:
                def got(body, i=i, c=c, sp=sp, lc=lc, a0=a0):
                    h = int.from_bytes(body, "little")
                    if h in c.hashes:
                        j = c.hashes.index(h)
                        out[i] = j
                        for nm in c.names[j]:
                            hs["by"][nm] = hs["by"].get(nm, 0) + 1
                    else:
                        miss.append((i, sp, lc, a0, c.n))
                reqs.append((CMD["HASH_MEM"], hash_payload(sp, lc, a0, c.n), 9, got))
                hs["cmds"] += 1
                hs["words"] += c.n
            else:
                miss.append((i, sp, lc, a0, c.n))
        self._send(reqs)
        for i, sp, lc, a0, n in miss:
            if cmds[i].hashes:
                hs["miss"] += 1

            def put(vals, i=i):
                out[i] = vals
            self._read(sp, lc, a0, n, put)
            self.res.stats["read_words"] += n
            hs["read_words"] += n
        reqs, self.reqs = self.reqs, []
        self._send(reqs)
        self.res.outcome[wid] = out

    # -- the program
    def load_window(self, base: int):
        chunk = self.prog.entries[base:base + self.inf.imem_depth]
        for i in range(0, len(chunk), self.max_i):
            pl = i.to_bytes(2, "little")
            for e in chunk[i:i + self.max_i]:
                pl += b"".join(((e >> (64 * k)) & MASK64).to_bytes(8, "little") for k in range(IMEM_LANES))
            self.reqs.append((CMD["WR_IMEM"], pl, 1, None))
        self.win_base = base
        self.res.stats["windows"] += 1

    def run_range(self, a: int, b: int) -> bool:
        dev, res, depth = self.dev, self.res, self.inf.imem_depth
        while a < b and not self.blocked:
            if depth == 0:
                raise SystemExit("device has no instruction memory")
            if self.win_base is None or not (self.win_base <= a < self.win_base + depth):
                self.load_window(a)
            self.flush()
            n = min(b, self.win_base + depth) - a
            dev.run(a - self.win_base, n)
            st = dev.wait_idle(self.run_timeout)
            res.stats["runs"] += 1
            res.stats["steps"] += st.steps
            if st.reason == 4:
                res.stop, res.stop_entry = st, self.win_base + st.pc
                res.stats["wait_word"] = self.win_base + st.pc
                self.blocked = True
                return True
            if st.reason != 0:
                res.stop, res.stop_entry = st, self.win_base + st.pc
                if st.reason == 1:
                    res.stats["e_range_word"] = self.win_base + st.info
                return False
            a += n
        return True

    def run(self) -> RunResult:
        dev, prog, res, smap = self.dev, self.prog, self.res, self.smap
        dev.reset()
        wids = event_windows(prog)
        if prog.entries:
            self.load_window(0)
        pc = 0
        for ei, (pos, d) in enumerate(prog.events):
            if pos > pc:
                if not self.run_range(pc, pos):
                    return self.finish()
                pc = pos
            if self.log:
                self.log(f"[{pos}] {d.text}")
            dep = smap.depth(d.space)
            locs = self.topo.locations(d.space, d.loc) if dep else []
            if not locs or (self.blocked and d.op == "set"):
                if not d.text.startswith("r "):
                    res.stats["skipped_d"] += 1
                continue
            if d.op == "set":
                if self.gets or self.get_wid is not None:
                    self.flush()                  # the reads before it see the state before it
                words = long_words(d)
                keep = [w for w in words if w[0] < dep]
                for f in locs:
                    res.stats["sets"] += 1
                    res.stats["dropped"] += len(words) - len(keep)
                    for a, v, m in keep:
                        sp, lc, ta = smap.target(d.space, f, a)
                        self._put_write(sp, lc, ta, v, m)
                continue
            if self.plan is not None:
                if self.get_wid is not None and self.get_wid != wids[ei]:
                    self.flush()
                self.get_wid = wids[ei]
                res.stats["gets"] += len(locs)
                continue
            units = get_units(d)
            for f in locs:
                res.stats["gets"] += 1
                vals: dict = {}
                self.gets.append((units, loc_text(d.space, f), vals))
                for run in _addr_runs(lw for _, _, lw, _ in units if lw is not None and lw < dep):
                    sp, lc, a0 = smap.target(d.space, f, run[0])
                    self._read(sp, lc, a0, len(run), lambda got, run=run, vals=vals: vals.update(zip(run, got)))
                    res.stats["read_words"] += len(run)
        if len(prog.entries) > pc:
            self.run_range(pc, len(prog.entries))
        self.flush()
        return self.finish()

    def finish(self) -> RunResult:
        self.reqs, self.wbuf, self.gets, self.get_wid = [], {}, [], None   # nothing more after a stop
        if self.plan is not None and self.want_records:
            if self.plan.windows and any(c.values is None for cmds in self.plan.windows.values() for c in cmds):
                raise ValueError("records=True needs the plan with the candidates' values (not stripped)")
            self.res.records = rebuild_records(self.prog, self.topo, space_depths(self.smap), self.plan,
                                               self.res.outcome)
        return self.res


# ----------------------------------------------------------------------------- CLI
def connect(a) -> Device:
    link = Link.open(a.port, a.baud, timeout=0.2, verbose=a.verbose)
    dev = Device(link)
    return dev


def cmd_ping(dev, a):
    t0 = time.perf_counter()
    for _ in range(a.count):
        dev.ping(bytes(random.getrandbits(8) for _ in range(a.size)))
    dt = (time.perf_counter() - t0) / a.count
    print(f"PING ok: {a.count} x {a.size} B payload, {dt * 1000:.2f} ms per round trip")


def cmd_info(dev, a):
    i = dev.info()
    print(f"protocol v{i.proto}  design 0x{i.design_id:02x}  flags 0x{i.flags:02x}")
    print(f"clock {i.clk_hz} Hz  div {i.div_q8 / 256:.3f} clk/bit = {i.baud:.0f} baud")
    print(f"payload buffer {i.pbuf} B  rx fifo {i.rxfifo} B  tx fifo {i.txfifo} B  imem {i.imem_depth} entries")
    print("topology n/c/b/m/p = " + "/".join(str(x) for x in i.topo))
    for sid, dep in sorted(i.space_depth.items()):
        print(f"  space 0x{sid:02x} {SPACE_BY_ID.get(sid, '?'):5s} {dep} long words")


def cmd_status(dev, a):
    s = dev.status()
    print(f"core {'RUNNING' if s.busy else 'idle'}  reason {s.reason_name}  pc {s.pc}  info {s.info}  "
          f"steps {s.steps}")
    print(f"link: crc_err {s.crc_err}  frame_err {s.frame_err}  overrun {s.overrun}  timeout {s.timeout}  "
          f"div {s.div_q8 / 256:.3f}  meas {s.meas}{'  (probation)' if s.probation else ''}")


def cmd_reset(dev, a):
    dev.reset(a.clear)
    print("RESET ok")


def cmd_write(dev, a):
    sp, lc = parse_space(a.space), parse_loc(a.loc)
    if a.file:
        data = open(a.file, "rb").read()
        data += b"\0" * (-len(data) % 8)
        words = [int.from_bytes(data[i:i + 8], "little") for i in range(0, len(data), 8)]
    else:
        words = [int(w, 16) for w in a.values]
    dev.write(sp, lc, int(a.addr, 0), words, mask=int(a.mask, 16), window=a.window)
    print(f"wrote {len(words)} long words")


def cmd_read(dev, a):
    sp, lc = parse_space(a.space), parse_loc(a.loc)
    addr = int(a.addr, 0)
    vals = dev.read(sp, lc, addr, a.n, window=a.window)
    name = SPACE_BY_ID.get(sp, f"S{sp:02x}")
    f = loc_fields(lc)
    loc = "".join(f"{k}{f[k]}" for k, _ in CHIP_DIMS[:SPACE_LEVEL.get(name, 5)])
    for i, v in enumerate(vals):
        print(f"{name} {loc} 0x{addr + i:04x} {v:016x}")


def cmd_hash(dev, a):
    """HASH_MEM (WP44): the device's CRC-64 per piece of pbuf / 8 long words; --check reads them too and
    compares with the host's hash of the values read."""
    if not dev.info().has_hash:
        raise SystemExit("the design has no HASH_MEM (INFO capability bit 0)")
    sp, lc = parse_space(a.space), parse_loc(a.loc)
    addr = int(a.addr, 0)
    step = dev.info().pbuf // 8
    hs = dev.hash(sp, lc, addr, a.n, window=a.window)
    vals = dev.read(sp, lc, addr, a.n, window=a.window) if a.check else None
    bad = 0
    for k, h in enumerate(hs):
        n = min(step, a.n - k * step)
        line = f"0x{addr + k * step:06x} {n:4d} {h:016x}"
        if vals is not None:
            ok = words_hash(vals[k * step:k * step + n]) == h
            bad += not ok
            line += "  read: " + ("same" if ok else "DIFFERENT")
        print(line)
    if bad:
        sys.exit(1)


def read_ndmp(path: str) -> dict:
    """An ndmp file (contract 06 section 4) as {(space, loc, addr): value} (mncore/tools/golden/ndmp.py)."""
    out = {}
    with open(path, encoding="utf-8") as fh:
        for line in fh:
            if line.startswith("#") or not line.strip():
                continue
            sp, lc, ad, v = line.split()
            out[(sp, lc, int(ad, 16))] = int(v, 16)
    return out


def cmd_run(dev, a):
    if a.asm is None:
        if a.count is None:
            raise SystemExit("run: give an .asm file or --start/--count")
        dev.run(a.start, a.count)
        if a.no_wait:
            print("RUN started")
            return
        st = dev.wait_idle(a.run_timeout)
        print(f"RUN done: reason {st.reason_name} pc {st.pc} steps {st.steps} info {st.info}")
        if st.reason:
            sys.exit(2)
        return
    prog = parse_asm(open(a.asm, encoding="utf-8").read())
    inf = dev.info()
    topo = Topology(tuple(int(x) for x in a.topo.split(","))) if a.topo else Topology(inf.topo)
    smap = TestSpaceMap() if a.map_test else SpaceMap(inf)
    if a.map_test and not a.topo:
        topo = Topology((1, 1, 1, 1, 1))
    log = (lambda s: print(s, file=sys.stderr)) if a.verbose else None
    plan = None
    if a.expect and not a.full_read:
        srcs = [(os.path.basename(f), read_ndmp(f)) for f in a.expect]
        plan = plan_reads(prog, topo, space_depths(smap), srcs, inf.pbuf // 8)
    t0 = time.monotonic()
    r = execute_program(dev, prog, topo, smap, a.run_timeout, log, window=a.window, plan=plan)
    lines = r.lines()
    out = "# ndmp v1\n" + f"# producer: mnhost (design 0x{inf.design_id:02x})\n# src: {a.asm}\n"
    out += "".join(l + "\n" for l in lines)
    if a.output:
        with open(a.output, "w", encoding="utf-8", newline="\n") as fh:
            fh.write(out)
    else:
        sys.stdout.write(out)
    s = r.stats
    print(f"{len(prog.entries)} entries, {len(prog.events)} d / r lines ({s['skipped_d']} skipped: space or location "
          f"not implemented), {s['rlines']} r lines, {s['runs']} RUNs, {s['steps']} steps, {len(lines)} ndmp "
          f"lines, {time.monotonic() - t0:.1f} s", file=sys.stderr)
    if s["dropped"]:
        print(f"warning: {s['dropped']} long words of d set beyond the implemented depth were dropped",
              file=sys.stderr)
    h = s.get("hash")
    if h == "unsupported":
        print("--expect: the design has no HASH_MEM (INFO capability); every d get was read", file=sys.stderr)
    elif isinstance(h, dict):
        print(f"hashes: {h['cmds']} HASH_MEM of {h['words']} long words, matched {h['by']}, {h['miss']} matched "
              f"none; {s['read_words']} long words read", file=sys.stderr)
    if r.stop is not None and r.stop.reason == 4:
        print(f"WAIT at entry {r.stop_entry} (tag {r.stop.info}): the program blocks there (as on the official "
              f"emulator); the d gets show that state", file=sys.stderr)
    elif r.stop is not None:
        st = r.stop
        extra = f" (word {s['e_range_word']})" if st.reason == 1 else f" info {st.info:#x}"
        print(f"STOPPED: {st.reason_name} at entry {r.stop_entry}{extra}", file=sys.stderr)
        sys.exit(2)


def cmd_baud(dev, a):
    exact = dev.set_baud(a.rate, calibrate=not a.no_calibrate)
    clk = dev.info().clk_hz
    host = clk / dev.measure_host_bit()
    print(f"device now at {exact:.0f} baud (div {dev.info().div_q8 / 256:.3f} clk/bit); host bridge measured "
          f"at {host:.0f} baud; use --baud {a.rate} for later commands")


def bl616_shell(port: str, lines: list[str], settle: float = 0.5) -> str:
    """Talk to the BL616 debugger's own shell: Ctrl-X and Ctrl-C as separate writes leave the UART bridge
    (Sipeed: Tang Nano 20K unbox guide).  Measured: `choose uart` does NOT bring the FPGA -> PC direction back,
    so every use of the shell must end with `reboot`.  Returns everything the shell printed."""
    import serial
    s = serial.Serial(port, 115200, timeout=0.2)
    out = bytearray()
    try:
        for chunk in [b"\x18", b"\x03", b"\r"] + [l.encode() + b"\r" for l in lines]:
            s.write(chunk)
            time.sleep(settle)
            try:
                out += s.read(s.in_waiting or 1)
            except Exception:              # the port disappears on `reboot`
                break
    finally:
        try:
            s.close()
        except Exception:
            pass
    return re.sub(r"\x1b\[[0-9;]*m", "", out.decode("latin-1"))


def cmd_bridge(a):
    from serial.tools import list_ports
    port = a.port if a.port and a.port not in ("auto", "fake") else find_port()
    text = bl616_shell(port, (["uart_info"] if a.action == "info" else []) + ["reboot"])
    present = lambda: any(p.device == port for p in list_ports.comports())
    t0 = time.monotonic()
    while present() and time.monotonic() - t0 < 3:          # wait for the port to drop ...
        time.sleep(0.1)
    while not present() and time.monotonic() - t0 < 15:     # ... and to come back
        time.sleep(0.2)
    time.sleep(2)
    print(text.replace("\r", ""))
    print(f"{port} {'is back' if present() else 'did not come back'}; reload the FPGA SRAM image if needed")


def bench_one(dev, size: int, window: int, rng: random.Random) -> dict:
    words = [rng.getrandbits(64) for _ in range(size // 8)]
    sp = SPACES["TEST"]
    t0 = time.perf_counter()
    dev.write(sp, 0, 0, words, window=window)
    t1 = time.perf_counter()
    back = dev.read(sp, 0, 0, len(words), window=window)
    t2 = time.perf_counter()
    bad = sum(1 for x, y in zip(words, back) if x != y) + abs(len(words) - len(back))
    t3 = time.perf_counter()
    n = 0
    while time.perf_counter() - t3 < 0.5:
        dev.ping()
        n += 1
    rtt = (time.perf_counter() - t3) / n
    return {"write_s": t1 - t0, "read_s": t2 - t1, "bad": bad, "rtt_ms": rtt * 1000}


def cmd_bench(dev, a):
    rng = random.Random(a.seed)
    inf = dev.info()
    if SPACES["TEST"] not in inf.space_depth:
        raise SystemExit("bench needs the board_test design (TEST space)")
    size = min(a.size, inf.space_depth[SPACES["TEST"]] * 8)
    start_baud = dev.link.baudrate
    rows = []
    for baud in [int(x) for x in a.bauds.split(",")]:
        try:
            if baud != dev.link.baudrate:
                exact = dev.set_baud(baud, calibrate=not a.no_calibrate)
            else:
                exact = dev.info().baud
        except ProtocolError as e:
            print(f"{baud:>9}: SET_BAUD failed: {e}")
            rows.append((baud, None))
            continue
        host = inf.clk_hz / dev.measure_host_bit()
        print(f"{baud:>9}: FPGA div {dev.info().div_q8 / 256:.3f} clk/bit = {exact:.0f} baud, "
              f"bridge measured {host:.0f} baud ({(host / baud - 1) * 100:+.2f} %)")
        dev.reset(clear_counters=True)
        for window in [int(x) for x in a.windows.split(",")]:
            for rep in range(a.repeat):
                r = bench_one(dev, size, window, rng)
                st = dev.status()
                wr = size / r["write_s"] / 1024
                rd = size / r["read_s"] / 1024
                wire = baud / 10 / 1024
                print(f"{baud:>9} (exact {exact:.0f}) win={window:<5} {size} B: write {wr:7.1f} KiB/s, "
                      f"read {rd:7.1f} KiB/s (wire max {wire:.1f}), mismatches {r['bad']}, "
                      f"ping rtt {r['rtt_ms']:.2f} ms, crc_err {st.crc_err} frame_err {st.frame_err} "
                      f"overrun {st.overrun} timeout {st.timeout} retries {dev.link.stats['retries']}")
                rows.append((baud, r))
    if dev.link.baudrate != start_baud and not a.stay:
        dev.set_baud(start_baud)
    bad = any(r is None or r["bad"] for _, r in rows)
    sys.exit(1 if bad else 0)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--port", default=os.environ.get("MNHOST_PORT", "auto"))
    ap.add_argument("--baud", type=int, default=int(os.environ.get("MNHOST_BAUD", "1000000")))
    ap.add_argument("-v", "--verbose", action="store_true")
    sub = ap.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("ping"); p.add_argument("--size", type=int, default=0)
    p.add_argument("--count", type=int, default=1); p.set_defaults(fn=cmd_ping)
    sub.add_parser("info").set_defaults(fn=cmd_info)
    sub.add_parser("status").set_defaults(fn=cmd_status)
    p = sub.add_parser("reset"); p.add_argument("--clear", action="store_true", help="also clear link counters")
    p.set_defaults(fn=cmd_reset)

    p = sub.add_parser("write", help="write long words: SPACE LOC ADDR HEX...")
    p.add_argument("space"); p.add_argument("loc"); p.add_argument("addr"); p.add_argument("values", nargs="*")
    p.add_argument("--file", help="binary file (little-endian long words)")
    p.add_argument("--mask", default="ff"); p.add_argument("--window", type=int, default=0)
    p.set_defaults(fn=cmd_write)

    p = sub.add_parser("read", help="read long words: SPACE LOC ADDR N (prints ndmp lines)")
    p.add_argument("space"); p.add_argument("loc"); p.add_argument("addr"); p.add_argument("n", type=int)
    p.add_argument("--window", type=int, default=0); p.set_defaults(fn=cmd_read)

    p = sub.add_parser("hash", help="HASH_MEM: SPACE LOC ADDR N (the CRC-64 of each piece; WP44)")
    p.add_argument("space"); p.add_argument("loc"); p.add_argument("addr"); p.add_argument("n", type=int)
    p.add_argument("--check", action="store_true", help="also read the range and compare")
    p.add_argument("--window", type=int, default=0); p.set_defaults(fn=cmd_hash)

    p = sub.add_parser("run", help="run an .asm (flat, no packer) or a raw RUN")
    p.add_argument("asm", nargs="?")
    p.add_argument("-o", "--output", help="ndmp output file (default stdout)")
    p.add_argument("--start", type=int, default=0); p.add_argument("--count", type=int)
    p.add_argument("--no-wait", action="store_true")
    p.add_argument("--topo", help="override implemented topology n,c,b,m,p (default from INFO)")
    p.add_argument("--map-test", action="store_true",
                   help="board_test smoke test: map every space into the TEST memory")
    p.add_argument("--run-timeout", type=float, default=30.0)
    p.add_argument("--window", type=int, default=0,
                   help="WP44: send the commands between RUNs in batches (response bytes in flight, e.g. 4096)")
    p.add_argument("--expect", action="append", default=[],
                   help="WP44: an expected ndmp (repeatable); with HASH_MEM the d gets that match are not read")
    p.add_argument("--full-read", action="store_true", help="ignore --expect: read every d get")
    p.set_defaults(fn=cmd_run)

    p = sub.add_parser("baud", help="switch the device baud rate (until reset)")
    p.add_argument("rate", type=int)
    p.add_argument("--no-calibrate", action="store_true", help="keep the nominal divider")
    p.set_defaults(fn=cmd_baud)

    p = sub.add_parser("bench", help="64 KiB write/read check and speed per baud rate (board_test)")
    p.add_argument("--bauds", default="1000000,2000000,3000000")
    p.add_argument("--size", type=int, default=65536)
    p.add_argument("--windows", default="0,4096",
                   help="pipelining windows to test (response bytes in flight; 0 = stop-and-wait)")
    p.add_argument("--repeat", type=int, default=1)
    p.add_argument("--seed", type=int, default=1)
    p.add_argument("--stay", action="store_true", help="leave the device at the last baud rate")
    p.add_argument("--no-calibrate", action="store_true", help="use the nominal FPGA divider")
    p.set_defaults(fn=cmd_bench)

    p = sub.add_parser("bridge", help="BL616 debugger shell: reboot (recovers a hung UART bridge, like "
                                      "re-plugging USB) or info (uart_info, then reboot)")
    p.add_argument("action", choices=["info", "reboot"])
    p.set_defaults(fn=None)

    a = ap.parse_args(argv)
    if a.cmd == "bridge":
        cmd_bridge(a)
        return
    dev = connect(a)
    try:
        a.fn(dev, a)
    except (ProtocolError, DeviceError) as e:
        print(f"error: {e}", file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    main()
