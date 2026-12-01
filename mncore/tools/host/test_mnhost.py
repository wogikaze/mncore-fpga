"""Offline tests for mnhost (no board needed):  python mncore/tools/host/test_mnhost.py"""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import mnhost as mh                      # noqa: E402
from fakedev import FakeDevice           # noqa: E402


def dev_on_fake(**kw):
    fd = FakeDevice(**kw)
    return mh.Device(mh.Link(fd)), fd


J0 = "j " + "0" * 426
J1 = "j " + "1" + "0" * 425
M0 = "m " + "1" * 82


class Framing(unittest.TestCase):
    def test_crc_check_value(self):
        self.assertEqual(mh.crc8(b"123456789"), 0xF4)

    def test_encode(self):
        f = mh.encode_frame(0x01, b"\x11\x22")
        self.assertEqual(f[:4], bytes([0xA5, 0x01, 0x02, 0x00]))
        self.assertEqual(f[-1], mh.crc8(f[1:-1]))

    def test_loc(self):
        self.assertEqual(mh.parse_loc("n0c0b0m0p1"), 1)
        self.assertEqual(mh.parse_loc("n3c1b7m15p3"), 0xFFF)
        self.assertEqual(mh.loc_fields(mh.parse_loc("n1c0b2m3p0")), {"n": 1, "c": 0, "b": 2, "m": 3, "p": 0})


class AsmParsing(unittest.TestCase):
    def test_dline_forms(self):
        d = mh.parse_dline("d set $lm0n0c0b0m0p0 2 0123456789ABCDEFFEDCBA9876543210")
        self.assertEqual((d.space, d.width, d.addr, d.loc, d.count), ("LM0", "l", 0, {"n": 0, "c": 0, "b": 0, "m": 0, "p": 0}, 2))
        self.assertEqual(d.payload, [0x0123456789ABCDEF, 0xFEDCBA9876543210])
        d = mh.parse_dline("d getd $d0n0 1 # expect=\"Hello, w\"")
        self.assertEqual((d.op, d.space, d.addr, d.loc, d.count), ("get", "DRAM", 0, {"n": 0}, 1))
        d = mh.parse_dline("d get $lltn0c0b0m0p0 4")
        self.assertEqual((d.space, d.width), ("T", "ll"))
        d = mh.parse_dline("d get $ln0n0c0b0m0p1 1")
        self.assertEqual((d.space, d.addr, d.loc["p"]), ("LM1", 0, 1))
        d = mh.parse_dline("d set $lb4n0c0b0 1 1111222233334444")
        self.assertEqual((d.space, d.addr, d.loc), ("L1BM", 4, {"n": 0, "c": 0, "b": 0}))
        d = mh.parse_dline("d get $lr0n0c0m0p0 1")                       # no b: all L1Bs
        self.assertEqual(d.loc, {"n": 0, "c": 0, "m": 0, "p": 0})

    def test_payload_sugar(self):
        # SDM 3.4.4 table 3.4: all four notations give 0x0123456789abcdef
        for t in ["0123456789abcdef", "l123456789abcdef", "s1234567_89abcdef", "h123_4567_89ab_cdef"]:
            self.assertEqual(mh.parse_payload(t), [0x0123456789ABCDEF], t)
        self.assertEqual(mh.parse_payload("h1_2_3_4h5_6_7_8"), [0x0001000200030004, 0x0005000600070008])
        self.assertEqual(mh.parse_payload("l4321hf_e_d_c"), [0x4321, 0x000F000E000D000C])

    def test_word_mapping(self):
        # SDM 3.4.4 example 3: d set $m0 2 h1_2_3_4h5_6_7_8 -> LM0 long word 0 = 0x0001000200050006
        d = mh.parse_dline("d set $m0n0c0b0m0p0 2 h1_2_3_4h5_6_7_8")
        lw = mh.long_words(d)
        self.assertEqual(lw, [(0, 0x0001000200000000, 0xF0), (0, 0x0000000000050006, 0x0F)])
        runs = list(mh._runs(lw))
        self.assertEqual(runs, [[(0, 0x0001000200050006, 0xFF)]])
        # odd word address -> low half
        d = mh.parse_dline("d set $m5n0c0b0m0p0 1 99999999CCCCCCCC")
        self.assertEqual(mh.long_words(d), [(2, 0x99999999, 0x0F)])
        # $lm word address 8 = long word 4
        d = mh.parse_dline("d get $lm8n0c0b0m0p0 2")
        self.assertEqual([a for a, _, _ in mh.long_words(d)], [4, 5])
        # T: $lt n -> MSB long word of each cycle; $llt -> both
        d = mh.parse_dline("d get $ltn0c0b0m0p0 2")
        self.assertEqual([a for a, _, _ in mh.long_words(d)], [0, 2])
        d = mh.parse_dline("d set $lltn0c0b0m0p0 2 " + "1" * 16 + "2" * 16 + "3" * 16 + "4" * 16)
        self.assertEqual([a for a, _, _ in mh.long_words(d)], [0, 1, 2, 3])

    def test_program(self):
        text = "\n".join(["d set $lm0 1 00000000000000AA", J0, J1, "d get $lm0n0c0b0m0p0 1", M0, J0,
                          "d getd $d0n0 1"])
        p = mh.parse_asm(text)
        self.assertEqual(len(p.entries), 4)
        self.assertEqual([pos for pos, _ in p.events], [0, 2, 4])
        self.assertEqual(p.entries[1] >> 446, mh.IMEM_TYPE_J)
        self.assertEqual(p.entries[1] & ((1 << 426) - 1), 1 << 425)        # pos 0 -> jw[425]
        self.assertEqual(p.entries[2] >> 446, mh.IMEM_TYPE_M)
        self.assertEqual(p.entries[2] & ((1 << 446) - 1), (1 << 82) - 1)
        with self.assertRaises(ValueError):
            mh.parse_asm("i 0101")

    def test_rlines_merged(self):
        """WP37: consecutive r lines with continuing addresses are one DRAM write; a gap, another group
        or a word between them starts a new one."""
        text = "\n".join(["r 0 000000010 001 " + "1" * 16, "r 0 000000011 002 " + "2" * 32,
                          "r 0 000000020 001 " + "3" * 16, "r 1 000000021 001 " + "4" * 16, J0,
                          "r 0 000000022 001 " + "5" * 16])
        p = mh.parse_asm(text)
        self.assertEqual(len(p.rlines), 5)
        ops = [(pos, d.space, d.loc, d.addr, d.count) for pos, d in p.events]
        self.assertEqual(ops, [(0, "DRAM", {"n": 0}, 0x10, 3), (0, "DRAM", {"n": 0}, 0x20, 1),
                               (0, "DRAM", {"n": 1}, 0x21, 1), (1, "DRAM", {"n": 0}, 0x22, 1)])
        self.assertEqual(p.events[0][1].payload, [0x1111111111111111, 0x2222222222222222, 0x2222222222222222])

    def test_topology(self):
        t = mh.Topology((1, 1, 2, 1, 4))
        self.assertEqual(len(t.locations("LM0", {})), 8)
        self.assertEqual(len(t.locations("LM0", {"n": 0, "c": 0, "m": 0, "p": 0})), 2)  # b0, b1
        self.assertEqual(t.locations("LM0", {"p": 5}), [])                              # not implemented
        self.assertEqual(t.locations("L1BM", {}), [{"n": 0, "c": 0, "b": 0}, {"n": 0, "c": 0, "b": 1}])
        self.assertEqual(t.locations("DRAM", {"n": 0}), [{"n": 0}])


class DeviceOps(unittest.TestCase):
    def test_info_status(self):
        dev, fd = dev_on_fake()
        inf = dev.info()
        self.assertEqual((inf.proto, inf.pbuf, inf.imem_depth, inf.topo), (1, 2048, 64, (1, 1, 1, 1, 1)))
        self.assertEqual(inf.space_depth[0x0F], 8192)
        self.assertEqual((inf.rxfifo, inf.txfifo), (2048, 2048))
        st = dev.status()
        self.assertFalse(st.busy)

    def test_write_read_multi_frame(self):
        dev, fd = dev_on_fake()
        words = [(i * 0x9E3779B97F4A7C15) & mh.MASK64 for i in range(1000)]
        dev.write(0x0F, 0, 5, words)
        self.assertEqual(dev.read(0x0F, 0, 5, 1000), words)
        dev.write(0x0F, 0, 5, words[:300], window=4096)                  # pipelined path
        self.assertEqual(dev.read(0x0F, 0, 5, 300, window=4096), words[:300])
        dev.write(0x0F, 0, 0, [0xFFFFFFFFFFFFFFFF])
        dev.write(0x0F, 0, 0, [0], mask=0x0F)
        self.assertEqual(dev.read(0x0F, 0, 0, 1), [0xFFFFFFFF00000000])

    def test_errors_and_retry(self):
        dev, fd = dev_on_fake()
        with self.assertRaises(mh.DeviceError) as cm:
            dev.read(0x0F, 0, 8190, 4)
        self.assertEqual((cm.exception.status, cm.exception.body), (5, (2).to_bytes(4, "little")))
        fd.corrupt_next_response = 1                                       # lost response -> retried
        self.assertEqual(dev.ping(b"abc"), b"abc")
        self.assertEqual(dev.link.stats["retries"], 1)

    def test_imem(self):
        dev, fd = dev_on_fake()
        ents = [mh.imem_entry("j", (1 << 425) | i) for i in range(40)]  # 2 frames (36 per frame)
        dev.write_imem(3, ents)
        e = ents[37]
        for k in range(7):
            self.assertEqual(fd.mem[(0, 0, (3 + 37) * 8 + k)], (e >> (64 * k)) & mh.MASK64)


class RunProgram(unittest.TestCase):
    def test_segments_and_ndmp(self):
        dev, fd = dev_on_fake(topo=(1, 1, 1, 1, 2))
        text = "\n".join([
            "d set $lm0 2 0123456789ABCDEFFEDCBA9876543210",          # all implemented PEs (p0, p1)
            "d set $m5n0c0b0m0p1 1 99999999CCCCCCCC",                   # word 5 = low half of long word 2
            J0, J0, J0,
            "d get $lm0n0c0b0m0p0 2",
            J0,
            "d get $lm4n0c0b0m0p1 1",
            "d get $lm0n0c0b0m0p3 1",                                   # p3 not implemented -> no lines
            J0, M0])
        lines, st = mh.run_program(dev, mh.parse_asm(text), mh.Topology((1, 1, 1, 1, 2)))
        self.assertIsNone(st)
        self.assertEqual(fd.runs, [(0, 3), (3, 1), (4, 2)])
        self.assertEqual(lines, sorted([
            "LM0 n0c0b0m0p0 0x0000 0123456789abcdef",
            "LM0 n0c0b0m0p0 0x0001 fedcba9876543210",
            "LM0 n0c0b0m0p1 0x0002 0000000099999999",
        ]))

    def test_imem_window(self):
        dev, fd = dev_on_fake(imem_depth=4)
        text = "\n".join([J0] * 10 + ["d get $lm0n0c0b0m0p0 1"] + [J0] * 3)
        lines, st = mh.run_program(dev, mh.parse_asm(text), mh.Topology())
        self.assertIsNone(st)
        # windows [0,4) [4,8) [8,12): run 8..9, stop for d get, continue 10..11 in the same window, then [12,16)
        self.assertEqual(fd.runs, [(0, 4), (0, 4), (0, 2), (2, 2), (0, 1)])

    def test_cli_on_fake(self):
        import io
        import tempfile
        from contextlib import redirect_stdout, redirect_stderr
        with tempfile.TemporaryDirectory() as td:
            asm = os.path.join(td, "t.asm")
            out = os.path.join(td, "t.ndmp")
            with open(asm, "w") as fh:
                fh.write("d set $lb4n0c0b0 1 1111222233334444\n" + J0 + "\nd get $lb4n0c0b0 1\n")
            buf = io.StringIO()
            with redirect_stdout(buf), redirect_stderr(io.StringIO()):
                mh.main(["--port", "fake", "run", asm, "-o", out])
            with open(out) as fh:
                text = fh.read()
            self.assertTrue(text.startswith("# ndmp v1\n"))
            self.assertEqual([l for l in text.splitlines() if not l.startswith("#")],
                             ["L1BM n0c0b0 0x0004 1111222233334444"])

    def test_ndmp_units_like_norm_gpfn3(self):
        """WP21: word access -> LM0W.., T 2c+k, OMR entry*4+cycle, cut at the INFO depth, skipped spaces."""
        sd = {0x00: 64 * 8, 0x01: 512, 0x02: 512, 0x03: 256, 0x04: 256, 0x05: 8, 0x10: 16}
        dev, fd = dev_on_fake(space_depth=sd)
        text = "\n".join([
            "r 0 000000000 001 3E8000003FE00000 # DRAM data",        # skipped (no DRAM)
            "d set $lm0 2 0123456789ABCDEFFEDCBA9876543210",
            "d set $lb0n0c0b0 1 1111222233334444",                   # no L1BM: skipped
            "d set $ln1022 2 AAAAAAAAAAAAAAAABBBBBBBBBBBBBBBB",       # long words 511 (kept) and 512 (dropped)
            J0,
            "d getf $m1n0c0b0m0p0 2",                                # words 1, 2 -> LM0W
            "d get $lm2n0c0b0m0p0 1",                                # long word 1
            "d get $lltn0c0b0m0p0 4",                                # T 0..7
            "d get $lt1n0c0b0m0p0 1",                                # T cycle 1, MSB long word -> 2
            "d get $omr0n0c0b0m0p0 2",                               # entry 0 (all ones) and entry 1
            "d get $omr17n0c0b0m0p0 1",                              # fixed pattern 10001
            "d get $ln0n0c0b0m0p0 2048",                             # cut at 512 long words
            "d get $lb0n0c0b0 4",                                    # no L1BM: skipped
        ])
        fd.mem[(0x05, 0, 3)] = 0x3333
        fd.mem[(0x10, 0, 1)] = 0x8421                               # cycle c nibble = bits 4c+3..4c
        r = mh.execute_program(dev, mh.parse_asm(text), mh.Topology())
        self.assertIsNone(r.stop)
        rec = r.records
        self.assertEqual(rec[("LM0W", "n0c0b0m0p0", 1)], 0x89ABCDEF)
        self.assertEqual(rec[("LM0W", "n0c0b0m0p0", 2)], 0xFEDCBA98)
        self.assertEqual(rec[("LM0", "n0c0b0m0p0", 1)], 0xFEDCBA9876543210)
        self.assertEqual(rec[("T", "n0c0b0m0p0", 3)], 0x3333)
        self.assertEqual(sorted(a for s, _, a in rec if s == "T"), list(range(8)))
        self.assertEqual([rec[("OMR", "n0c0b0m0p0", a)] for a in range(8)], [15, 15, 15, 15, 1, 2, 4, 8])
        # fixed pattern 1xxxx: cycle c takes bit 3 - c (mn_pe_lsu f_all)
        self.assertEqual([rec[("OMR", "n0c0b0m0p0", 68 + c)] for c in range(4)], [0, 0, 0, 15])
        self.assertEqual(len([1 for s, _, _ in rec if s == "LM1"]), 512)
        self.assertEqual(rec[("LM1", "n0c0b0m0p0", 511)], 0xAAAAAAAAAAAAAAAA)
        self.assertEqual(r.stats["dropped"], 1)
        self.assertEqual(r.stats["skipped_d"], 2)
        self.assertEqual(r.stats["rlines"], 1)
        self.assertFalse(any(s == "L1BM" for s, _, _ in rec))
        self.assertIn("LM0W n0c0b0m0p0 0x0001 0000000089abcdef", r.lines())
        # WP43: the pipelined d set / d get (window) give the same records
        dev2, fd2 = dev_on_fake(space_depth=sd)
        fd2.mem[(0x05, 0, 3)] = 0x3333
        fd2.mem[(0x10, 0, 1)] = 0x8421
        r2 = mh.execute_program(dev2, mh.parse_asm(text), mh.Topology(), window=4096)
        self.assertEqual(r2.records, r.records)
        self.assertEqual(r2.stats, r.stats)

    def test_stop_in_window(self):
        """A RUN that stops reports the program entry (window base + pc) and the E_RANGE word."""
        dev, fd = dev_on_fake(imem_depth=4)
        fd.stop_rule = lambda start, count: (1, start + 1, start + 1) if fd.runs[-1:] and len(fd.runs) == 2 else None
        text = "\n".join([J0] * 10)
        r = mh.execute_program(dev, mh.parse_asm(text), mh.Topology())
        self.assertEqual(fd.runs, [(0, 4), (0, 4)])
        self.assertEqual((r.stop.reason, r.stop_entry, r.stats["e_range_word"]), (1, 5, 5))


class HashAndBatch(unittest.TestCase):
    """WP44: HASH_MEM, the batched d set / d get commands and the planned reads."""

    SD = {0x00: 64 * 8, 0x01: 512, 0x02: 512, 0x03: 256, 0x04: 256, 0x05: 8, 0x06: 1024, 0x07: 2048,
          0x08: 4096, 0x09: 65536, 0x10: 16}

    def prog_text(self):
        lines = ["r 0 000000010 002 " + "0123456789abcdef" + "fedcba9876543210",
                 "d set $lm0 2 0123456789ABCDEFFEDCBA9876543210"]
        lines += [f"d set $m{2 * i}n0c0b0m0p1 1 {i:08X}00000000" for i in range(40)]      # one word each
        lines += [f"d set $m{2 * i + 1}n0c0b0m0p1 1 {i + 7:08X}00000000" for i in range(40)]
        lines += [J0, J0,
                  "d get $lm0n0c0b0m0p0 4",                 # replaced by the probe below: not fetched
                  "d getf $m0n0c0b0m0p1 80",                # words: long words 0..39 (both halves)
                  "d getf $m81n0c0b0m0p1 1",                # one half of long word 40: read
                  "d get $omr1n0c0b0m0p0 15",
                  "d get $lb0n0c0b0 8",
                  J0,
                  "d set $lm8n0c0b0m0p1 1 1111111111111111",
                  "d get $lm0n0c0b0m0p1 16",                # after the d set (another window)
                  J0,
                  "d get $lm0 64",                          # the probe: every implemented PE
                  "d get $lltn0c0b0m0p0 4",
                  "d get $d0n0 32"]
        return "\n".join(lines)

    def run_mode(self, hash=True, **kw):
        dev, fd = dev_on_fake(topo=(1, 1, 1, 1, 2), space_depth=self.SD, hash=hash)
        fd.mem[(0x10, 1, 3)] = 0x8421
        fd.mem[(0x05, 0, 5)] = 0x55
        fd.mem[(0x06, 0, 2)] = 0x2222

        def hook(start, count):                     # RUN changes the state: the windows must see it
            fd.mem[(0x01, 1, 9)] += 1
            fd.mem[(0x06, 0, 3)] += 3
        fd.run_hook = hook
        prog = mh.parse_asm(self.prog_text())
        plan = kw.pop("plan_from", None)
        if plan is not None:
            depth = mh.space_depths(mh.SpaceMap(dev.info()))
            kw["plan"] = mh.plan_reads(prog, mh.Topology(dev.info().topo), depth, plan)
        r = mh.execute_program(dev, prog, mh.Topology(dev.info().topo), **kw)
        return r, fd, kw.get("plan")

    def test_crc64(self):
        self.assertEqual(mh.crc64(b"123456789"), 0xB90956C775A41001)
        saved, mh._crc64_fast = mh._crc64_fast, None             # the pure Python form gives the same
        try:
            data = bytes(range(256)) * 9
            slow = mh.crc64(data)
        finally:
            mh._crc64_fast = saved
        self.assertEqual(mh.crc64(data), slow)
        self.assertEqual(mh.words_hash([0x0706050403020100]), mh.crc64(bytes(range(8))))

    def test_info_caps_and_hash(self):
        dev, fd = dev_on_fake()
        self.assertEqual((dev.info().caps, dev.info().has_hash), (0, False))          # 88-byte INFO
        dev, fd = dev_on_fake(hash=True)
        self.assertEqual((dev.info().caps, dev.info().has_hash), (1, True))
        words = [(i * 0x9E3779B97F4A7C15) & mh.MASK64 for i in range(300)]
        dev.write(0x0F, 0, 10, words)
        self.assertEqual(dev.hash(0x0F, 0, 10, 300), [mh.words_hash(words[:256]), mh.words_hash(words[256:])])
        self.assertEqual(dev.hash(0x0F, 0, 10, 300, window=4096), dev.hash(0x0F, 0, 10, 300))
        before = dev.hash(0x0F, 0, 100, 1)[0]
        dev.write(0x0F, 0, 100, [words[90] ^ 1])                                     # one bit
        self.assertNotEqual(dev.hash(0x0F, 0, 100, 1)[0], before)

    def test_batched_equals_simple(self):
        ref, fd0, _ = self.run_mode(hash=False)
        r, fd, _ = self.run_mode(hash=False, window=4096)
        self.assertEqual(r.records, ref.records)
        self.assertEqual(r.stats, ref.stats)
        self.assertEqual(r.records[("LM0W", "n0c0b0m0p1", 19)], 16 + 1)            # after the first RUN
        self.assertEqual(r.records[("LM0", "n0c0b0m0p1", 9)], (9 << 32 | 16) + 3)  # after the third
        self.assertEqual(r.records[("LM0", "n0c0b0m0p1", 4)], 0x1111111111111111)
        self.assertEqual(r.records[("LM0W", "n0c0b0m0p1", 3)], 8)
        self.assertEqual(r.records[("L1BM", "n0c0b0", 3)], 3)
        self.assertEqual(sorted(fd.mem.items()), sorted(fd0.mem.items()))
        # the 80 one-word d sets of PE 1 are one WR_MEM; the frames of before are one per d set and location
        wr = sum(1 for c, _ in fd.cmds if c == mh.CMD["WR_MEM"])
        wr0 = sum(1 for c, _ in fd0.cmds if c == mh.CMD["WR_MEM"])
        self.assertLess(wr, 8)
        self.assertGreater(wr0, 80)

    def test_plan_all_match(self):
        ref, _, _ = self.run_mode(hash=False)
        r, fd, plan = self.run_mode(plan_from=[("official", ref.records)], window=4096)
        self.assertEqual(r.records, ref.records)
        h = r.stats["hash"]
        self.assertEqual(h["miss"], 0)
        self.assertEqual(h["by"].get("official"), h["cmds"])
        # read: only long word 40 of PE 1 (one half known) and nothing of the replaced d get
        self.assertEqual(r.stats["read_words"], 1)
        self.assertEqual(sum(1 for c, _ in fd.cmds if c == mh.CMD["RD_MEM"]), 1)
        self.assertGreater(h["words"], 64 * 2 + 40 + 15)
        # stop-and-wait gives the same
        r0, _, _ = self.run_mode(plan_from=[("official", ref.records)])
        self.assertEqual(r0.records, ref.records)

    def test_plan_mismatch_is_read(self):
        ref, _, _ = self.run_mode(hash=False)
        bad = dict(ref.records)
        bad[("LM0", "n0c0b0m0p0", 33)] ^= 0x10                                    # one value differs
        bad[("OMR", "n0c0b0m0p0", 4 * 3 + 1)] ^= 1
        r, _, _ = self.run_mode(plan_from=[("wrong", bad)], window=4096)
        self.assertEqual(r.records, ref.records)                                  # read where it differs
        self.assertEqual(r.stats["hash"]["miss"], 2)
        # a second source that is right takes those ranges
        r2, _, _ = self.run_mode(plan_from=[("wrong", bad), ("right", ref.records)], window=4096)
        self.assertEqual(r2.records, ref.records)
        self.assertEqual(r2.stats["hash"]["miss"], 0)
        self.assertEqual(r2.stats["hash"]["by"]["right"], r2.stats["hash"]["cmds"])
        self.assertEqual(r2.stats["hash"]["by"]["wrong"], r2.stats["hash"]["cmds"] - 2)
        # a missing record: that range is read, the records are still those of the full read
        part = {k: v for k, v in ref.records.items() if k != ("L1BM", "n0c0b0", 5)}
        r3, _, _ = self.run_mode(plan_from=[("part", part)], window=4096)
        self.assertEqual(r3.records, ref.records)

    def test_plan_outcome_rebuild(self):
        ref, _, _ = self.run_mode(hash=False)
        dev, fd = dev_on_fake(topo=(1, 1, 1, 1, 2), space_depth=self.SD, hash=True)
        prog = mh.parse_asm(self.prog_text())
        topo = mh.Topology(dev.info().topo)
        depth = mh.space_depths(mh.SpaceMap(dev.info()))
        ok, _, _ = self.run_mode(plan_from=[("official", ref.records)], window=4096, records=False)
        self.assertEqual(ok.records, {})
        plan = mh.plan_reads(prog, topo, depth, [("official", ref.records)])
        self.assertEqual(mh.rebuild_records(prog, topo, depth, plan, ok.outcome), ref.records)
        with self.assertRaises(ValueError):          # records need the values
            self.run_mode(plan_from=None, window=4096, plan=plan.stripped())

    def test_plan_without_hash_device(self):
        ref, _, _ = self.run_mode(hash=False)
        r, fd, _ = self.run_mode(hash=False, plan_from=[("official", ref.records)], window=4096)
        self.assertEqual(r.stats["hash"], "unsupported")
        self.assertEqual(r.records, ref.records)
        self.assertFalse(any(c == mh.CMD["HASH_MEM"] for c, _ in fd.cmds))

    def test_cli_expect_and_hash(self):
        import io
        import tempfile
        from contextlib import redirect_stdout, redirect_stderr
        with tempfile.TemporaryDirectory() as td:
            asm = os.path.join(td, "t.asm")
            exp = os.path.join(td, "t.ndmp")
            with open(asm, "w") as fh:
                fh.write("d set $lb4n0c0b0 2 11112222333344445555666677778888\n" + J0 + "\nd get $lb0n0c0b0 8\n")
            with open(exp, "w") as fh:
                fh.write("# ndmp v1\n" + "".join(f"L1BM n0c0b0 0x{a:04x} {v:016x}\n" for a, v in
                                                  [(0, 0), (1, 0), (2, 0), (3, 0), (4, 0x1111222233334444),
                                                   (5, 0x5555666677778888), (6, 0), (7, 0)]))
            for port in ("fake", "fakehash"):
                err = io.StringIO()
                out = os.path.join(td, port + ".ndmp")
                with redirect_stdout(io.StringIO()), redirect_stderr(err):
                    mh.main(["--port", port, "run", asm, "-o", out, "--expect", exp, "--window", "4096"])
                with open(out) as fh:
                    lines = [l for l in fh.read().splitlines() if not l.startswith("#")]
                self.assertEqual(len(lines), 8)
                self.assertIn("L1BM n0c0b0 0x0005 5555666677778888", lines)
                if port == "fake":
                    self.assertIn("no HASH_MEM", err.getvalue())
                else:
                    self.assertIn("1 HASH_MEM of 8 long words", err.getvalue())
                    self.assertIn("0 matched none; 0 long words read", err.getvalue())
            buf = io.StringIO()
            with redirect_stdout(buf):
                mh.main(["--port", "fakehash", "hash", "TEST", "0", "0", "300", "--check"])
            self.assertEqual(len(buf.getvalue().splitlines()), 2)
            self.assertIn("read: same", buf.getvalue())

    def test_wait_stop(self):
        """After a WAIT the d gets still read (the official dump shows that state), in every mode."""
        text = "\n".join(["d set $lm0n0c0b0m0p0 1 00000000000000AA", J0, J0, "d get $lm0n0c0b0m0p0 1", J0,
                          "d set $lm0n0c0b0m0p0 1 00000000000000BB", J0, "d get $lm0n0c0b0m0p0 2"])
        res = []
        for kw in ({}, {"window": 4096}, "plan"):
            dev, fd = dev_on_fake(hash=True)
            fd.stop_rule = lambda start, count: (4, start + 1, 3) if fd.runs[-1:] == [(2, 1)] else None
            prog = mh.parse_asm(text)
            if kw == "plan":
                kw = {"window": 4096, "plan": mh.plan_reads(prog, mh.Topology(), mh.space_depths(
                    mh.SpaceMap(dev.info())), [("ref", res[0].records)])}
            res.append(mh.execute_program(dev, prog, mh.Topology(), **kw))
        for r in res:
            self.assertEqual(r.stop.reason, 4)
            self.assertEqual(r.records, {("LM0", "n0c0b0m0p0", 0): 0xAA, ("LM0", "n0c0b0m0p0", 1): 0})
        self.assertEqual(res[2].stats["hash"]["miss"], 0)


if __name__ == "__main__":
    unittest.main(verbosity=1)
