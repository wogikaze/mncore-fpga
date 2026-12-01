`timescale 1ns/1ps
// tb_board_hash (WP44): the HASH_MEM command of brd_host_if (HASH = 1) through the UART pin, and the default
// (HASH = 0) next to it. Both instances listen to the same UART line; the monitor reads the selected one.
// The memories are tb_hash_mem (random ready lines and read latencies, the same-clock answer included); the
// RUN stub is the board test's. The hash is checked against a model of CRC-64/GO-ISO over the bytes that
// RD_MEM returns (the testbench's copy of the memory), whose check value is tested first.
module tb_board_hash;
    localparam real CLK_NS = 1000.0 / 27.0;   // 27 MHz
    localparam integer TIMEOUT_CYC = 4000;
    localparam integer PROBATION_CYC = 30000;

    reg clk = 1'b0;
    always #(CLK_NS / 2.0) clk = ~clk;
    reg rst = 1'b1;
    reg uart_rx = 1'b1;
    wire [1:0] uart_tx;
    reg  sel = 1'b1;                    // the instance the monitor reads: 0 HASH = 0, 1 HASH = 1

    // ------------------------------------------------------------------ the two instances
    genvar g;
    generate
        for (g = 0; g < 2; g = g + 1) begin : g_dut
            wire        mw_valid, mw_ready, mw_err, mr_valid, mr_ready, mr_err, mr_rsp_valid;
            wire [7:0]  mw_space, mw_mask, mr_space;
            wire [15:0] mw_loc, mr_loc;
            wire [22:0] mw_addr, mr_addr;
            wire [63:0] mw_data, mr_rsp_data;
            wire        run_start, core_rst, core_busy;
            wire [15:0] run_pc, core_pc;
            wire [31:0] run_count, core_info, core_steps;
            wire [7:0]  core_reason;
            /* verilator lint_off UNUSEDSIGNAL */
            wire        d0, d1, d2, d3;
            /* verilator lint_on UNUSEDSIGNAL */
            brd_host_if #(
                .CLK_HZ(27000000), .BAUD(3000000), .TIMEOUT_CYC(TIMEOUT_CYC), .PROBATION_CYC(PROBATION_CYC),
                .DESIGN_ID(8'h5A), .INFO_FLAGS(8'h01), .IMEM_DEPTH(16'd64), .TOPO(40'h04_01_01_01_01),
                .SPACE_DEPTH((512'd8192 << (32 * 15)) | (512'd2048 << 32)), .HASH(g)
            ) u_host (
                .clk(clk), .rst(rst), .uart_rxd(uart_rx), .uart_txd(uart_tx[g]),
                .mw_valid(mw_valid), .mw_ready(mw_ready), .mw_err(mw_err), .mw_space(mw_space), .mw_loc(mw_loc),
                .mw_addr(mw_addr), .mw_data(mw_data), .mw_mask(mw_mask),
                .mr_valid(mr_valid), .mr_ready(mr_ready), .mr_err(mr_err), .mr_space(mr_space), .mr_loc(mr_loc),
                .mr_addr(mr_addr), .mr_rsp_valid(mr_rsp_valid), .mr_rsp_data(mr_rsp_data),
                .run_start(run_start), .run_pc(run_pc), .run_count(run_count), .core_rst(core_rst),
                .core_busy(core_busy), .core_reason(core_reason), .core_info(core_info), .core_pc(core_pc),
                .core_steps(core_steps), .dbg_rx_byte(d0), .dbg_tx_byte(d1), .dbg_err(d2), .dbg_probation(d3));
            tb_hash_mem #(.SEED(11 + g)) u_mem (
                .clk(clk), .rst(rst),
                .mw_valid(mw_valid), .mw_ready(mw_ready), .mw_err(mw_err), .mw_space(mw_space), .mw_loc(mw_loc),
                .mw_addr(mw_addr), .mw_data(mw_data), .mw_mask(mw_mask),
                .mr_valid(mr_valid), .mr_ready(mr_ready), .mr_err(mr_err), .mr_space(mr_space), .mr_loc(mr_loc),
                .mr_addr(mr_addr), .mr_rsp_valid(mr_rsp_valid), .mr_rsp_data(mr_rsp_data));
            brd_run_stub #(.IMEM_DEPTH(16'd64), .TICK(2000)) u_stub (
                .clk(clk), .rst(rst || core_rst), .run_start(run_start), .run_pc(run_pc), .run_count(run_count),
                .busy(core_busy), .reason(core_reason), .info(core_info), .pc(core_pc), .steps(core_steps));
        end
    endgenerate

    // ------------------------------------------------------------------ bookkeeping
    integer errors = 0;
    integer checks = 0;
    task check(input cond, input [8*64-1:0] msg);
        begin
            checks = checks + 1;
            if (!cond) begin
                errors = errors + 1;
                $display("  CHECK FAILED: %0s  (t=%0t)", msg, $time);
            end
        end
    endtask

    function [7:0] crc8(input [7:0] c, input [7:0] d);
        integer i;
        reg [7:0] x;
        begin
            x = c ^ d;
            for (i = 0; i < 8; i = i + 1) x = x[7] ? ((x << 1) ^ 8'h07) : (x << 1);
            crc8 = x;
        end
    endfunction

    // CRC-64/GO-ISO, one byte (reflected, poly x^64 + x^4 + x^3 + x + 1)
    function [63:0] crc64b(input [63:0] c, input [7:0] d);
        integer i;
        reg [63:0] x;
        begin
            x = c;
            for (i = 0; i < 8; i = i + 1) x = (x[0] ^ d[i]) ? ((x >> 1) ^ 64'hD800000000000000) : (x >> 1);
            crc64b = x;
        end
    endfunction

    // ------------------------------------------------------------------ UART models (as tb_board)
    real bit_ns = 1.0e9 / 3000000.0;
    task uart_put(input [7:0] b);
        integer i;
        begin
            uart_rx = 1'b0; #(bit_ns);
            for (i = 0; i < 8; i = i + 1) begin uart_rx = b[i]; #(bit_ns); end
            uart_rx = 1'b1; #(bit_ns);
        end
    endtask

    wire mon_tx = sel ? uart_tx[1] : uart_tx[0];
    reg [7:0] rxq [0:65535];
    integer   rq_w = 0, rq_r = 0;
    integer   mon_ferr = 0;
    initial begin : monitor
        reg [7:0] b;
        integer i;
        forever begin
            @(negedge mon_tx);
            #(bit_ns * 1.5);
            for (i = 0; i < 8; i = i + 1) begin b[i] = mon_tx; #(bit_ns); end
            if (mon_tx !== 1'b1) mon_ferr = mon_ferr + 1;
            rxq[rq_w[15:0]] = b;
            rq_w = rq_w + 1;
        end
    end

    reg [7:0] pl [0:4095];
    integer   pl_len;
    reg [7:0] rp [0:4095];
    integer   rp_len;
    reg [7:0] rp_cmd;

    task pl_clear; begin pl_len = 0; end endtask
    task put8(input [7:0] v);   begin pl[pl_len] = v; pl_len = pl_len + 1; end endtask
    task put16(input [15:0] v); begin put8(v[7:0]); put8(v[15:8]); end endtask
    task put32(input [31:0] v); begin put16(v[15:0]); put16(v[31:16]); end endtask
    task put64(input [63:0] v); begin put32(v[31:0]); put32(v[63:32]); end endtask
    function [15:0] get16(input integer i); get16 = {rp[i+1], rp[i]}; endfunction
    function [31:0] get32(input integer i); get32 = {rp[i+3], rp[i+2], rp[i+1], rp[i]}; endfunction
    function [63:0] get64(input integer i); get64 = {get32(i+4), get32(i)}; endfunction

    task send_frame(input [7:0] cmd);
        reg [7:0] c;
        integer i;
        begin
            c = crc8(8'd0, cmd);
            uart_put(8'hA5);
            uart_put(cmd);
            c = crc8(c, pl_len[7:0]);  uart_put(pl_len[7:0]);
            c = crc8(c, pl_len[15:8]); uart_put(pl_len[15:8]);
            for (i = 0; i < pl_len; i = i + 1) begin c = crc8(c, pl[i]); uart_put(pl[i]); end
            uart_put(c);
        end
    endtask

    task get_byte(output [7:0] b, output reg ok);
        real waited;
        begin
            waited = 0.0;
            while (rq_r == rq_w && waited < 20.0e6) begin #(200.0); waited = waited + 200.0; end
            ok = (rq_r != rq_w);
            b  = ok ? rxq[rq_r[15:0]] : 8'hxx;
            if (ok) rq_r = rq_r + 1;
        end
    endtask

    task recv_frame(output reg ok);
        reg [7:0] b, c;
        reg gb;
        integer i;
        begin
            ok = 1'b0;
            get_byte(b, gb);
            if (gb && b == 8'hA5) begin
                get_byte(rp_cmd, gb); c = crc8(8'd0, rp_cmd);
                get_byte(b, gb); c = crc8(c, b); rp_len = b;
                get_byte(b, gb); c = crc8(c, b); rp_len = rp_len + 256 * b;
                for (i = 0; i < rp_len && gb; i = i + 1) begin get_byte(rp[i], gb); c = crc8(c, rp[i]); end
                get_byte(b, gb);
                ok = gb && (b == c);
                if (!ok) $display("  bad response frame (crc %02x vs %02x)", b, c);
            end else begin
                $display("  no response / bad sync byte");
            end
        end
    endtask

    task expect_resp(input [7:0] cmd, input [7:0] want_status, input [8*48-1:0] name);
        reg ok;
        begin
            recv_frame(ok);
            check(ok, {name, ": response frame"});
            check(rp_cmd == (cmd | 8'h80), {name, ": response cmd"});
            check(rp_len >= 1 && rp[0] == want_status, {name, ": status"});
            if (rp[0] !== want_status) $display("    %0s: status %02x, want %02x", name, rp[0], want_status);
        end
    endtask

    task xact(input [7:0] cmd, input [7:0] want_status, input [8*48-1:0] name);
        begin
            send_frame(cmd);
            expect_resp(cmd, want_status, name);
        end
    endtask

    // the instance that does not answer the selected requests still answers on its own line: wait until both
    // are quiet before the monitor changes sides
    task select(input s);
        begin
            #(bit_ns * 400.0);
            sel = s;
            rq_r = rq_w;
        end
    endtask

    // ------------------------------------------------------------------ the testbench's copy of the memories
    reg [63:0] mt [0:8191];          // space 0x0F
    reg [63:0] ml [0:4*2048-1];      // space 0x01, loc 0..3
    integer i, j, k, n;
    reg [63:0] w, h, h2, hh [0:7];
    reg ok;

    function [63:0] mval(input [7:0] sp, input [15:0] loc, input integer a);
        mval = (sp == 8'h0F) ? mt[a] : ml[loc[1:0] * 2048 + a];
    endfunction

    function [63:0] model_hash(input [7:0] sp, input [15:0] loc, input integer a, input integer cnt);
        integer q, b;
        reg [63:0] c, v;
        begin
            c = {64{1'b1}};
            for (q = 0; q < cnt; q = q + 1) begin
                v = mval(sp, loc, a + q);
                for (b = 0; b < 8; b = b + 1) c = crc64b(c, v[8*b +: 8]);
            end
            model_hash = ~c;
        end
    endfunction

    task wr(input [7:0] sp, input [15:0] loc, input integer a, input integer cnt);
        begin
            pl_clear; put8(sp); put8(8'hFF); put16(loc); put32(a);
            for (k = 0; k < cnt; k = k + 1) begin
                w = {$random, $random};
                put64(w);
                if (sp == 8'h0F) mt[a + k] = w; else ml[loc[1:0] * 2048 + a + k] = w;
            end
            xact(8'h04, 8'h00, "WR_MEM");
        end
    endtask

    task hash_req(input [7:0] sp, input [15:0] loc, input integer a, input integer cnt);
        begin
            pl_clear; put8(sp); put8(8'h00); put16(loc); put32(a); put16(cnt);
        end
    endtask

    task hash_chk(input [7:0] sp, input [15:0] loc, input integer a, input integer cnt);
        begin
            hash_req(sp, loc, a, cnt);
            xact(8'h0A, 8'h00, "HASH_MEM");
            check(rp_len == 9, "HASH_MEM body is 8 bytes");
            h = model_hash(sp, loc, a, cnt);
            check(get64(1) === h, "HASH_MEM = model CRC-64/GO-ISO");
            if (get64(1) !== h)
                $display("    space %02x loc %0d addr %0d n %0d: got %016h want %016h", sp, loc, a, cnt, get64(1), h);
        end
    endtask

    task rd_chk(input [7:0] sp, input [15:0] loc, input integer a, input integer cnt);
        integer bad;
        begin
            pl_clear; put8(sp); put8(8'h00); put16(loc); put32(a); put16(cnt);
            xact(8'h05, 8'h00, "RD_MEM");
            check(rp_len == 1 + 8 * cnt, "RD_MEM length");
            bad = 0;
            for (k = 0; k < cnt; k = k + 1) if (get64(1 + 8 * k) !== mval(sp, loc, a + k)) bad = bad + 1;
            check(bad == 0, "RD_MEM data");
        end
    endtask

    // ------------------------------------------------------------------ test sequence
    initial begin
        for (i = 0; i < 8192; i = i + 1) mt[i] = 64'd0;
        for (i = 0; i < 4 * 2048; i = i + 1) ml[i] = 64'd0;
        repeat (20) @(posedge clk);
        rst = 1'b0;
        repeat (200) @(posedge clk);

        // the model's check value: CRC-64/GO-ISO("123456789") = 0xb90956c775a41001
        h = {64{1'b1}};
        h = crc64b(h, "1"); h = crc64b(h, "2"); h = crc64b(h, "3"); h = crc64b(h, "4"); h = crc64b(h, "5");
        h = crc64b(h, "6"); h = crc64b(h, "7"); h = crc64b(h, "8"); h = crc64b(h, "9");
        check(~h == 64'hb90956c775a41001, "model check value");

        $display("[1] HASH = 0: INFO 88 bytes, HASH_MEM unknown");
        select(1'b0);
        pl_clear; xact(8'h02, 8'h00, "INFO (HASH = 0)");
        check(rp_len == 89, "INFO length 88 with HASH = 0");
        check(rp[2] == 8'h5A && rp[20] == 8'h01, "INFO design id / flags");
        hash_req(8'h0F, 16'd0, 0, 4);
        xact(8'h0A, 8'h02, "HASH_MEM with HASH = 0 -> E_CMD");
        check(rp_len == 1, "E_CMD has no body");

        $display("[2] HASH = 1: INFO 92 bytes, capability word");
        select(1'b1);
        pl_clear; xact(8'h02, 8'h00, "INFO (HASH = 1)");
        check(rp_len == 93, "INFO length 92 with HASH = 1");
        check(rp[1] == 8'd1 && rp[2] == 8'h5A && rp[20] == 8'h01, "INFO version / design id / flags");
        check(get16(13) == 16'd64 && get32(21 + 4 * 15) == 32'd8192 && get32(21 + 4) == 32'd2048, "INFO depths");
        check(get16(85) == 16'd2048 && get16(87) == 16'd2048, "INFO fifo sizes");
        check(get32(89) == 32'd1, "INFO capabilities: bit 0 HASH_MEM");

        $display("[3] HASH_MEM against the model");
        wr(8'h0F, 16'd0, 0, 255);
        wr(8'h0F, 16'd0, 255, 255);
        wr(8'h0F, 16'd0, 510, 255);
        wr(8'h0F, 16'd0, 765, 255);
        wr(8'h0F, 16'd0, 8192 - 64, 64);
        wr(8'h01, 16'd2, 0, 200);
        wr(8'h01, 16'd3, 1848, 200);
        hash_chk(8'h0F, 16'd0, 0, 1);
        hash_chk(8'h0F, 16'd0, 0, 2);
        hash_chk(8'h0F, 16'd0, 5, 7);
        hash_chk(8'h0F, 16'd0, 100, 64);
        hash_chk(8'h0F, 16'd0, 1, 255);
        hash_chk(8'h0F, 16'd0, 0, 256);
        hash_chk(8'h0F, 16'd0, 700, 256);
        hash_chk(8'h0F, 16'd0, 2000, 256);                  // zeros
        hash_chk(8'h0F, 16'd0, 8192 - 256, 256);            // up to the last word
        hash_chk(8'h01, 16'd2, 0, 200);
        hash_chk(8'h01, 16'd3, 1848, 200);
        hash_chk(8'h01, 16'd1, 0, 3);                       // another location (zeros)

        $display("[4] RD_MEM and HASH_MEM in turn (the hash starts again at each command)");
        rd_chk(8'h0F, 16'd0, 0, 16);
        hash_chk(8'h0F, 16'd0, 0, 16);
        pl_clear; xact(8'h07, 8'h00, "STATUS");
        hash_chk(8'h0F, 16'd0, 0, 16);
        rd_chk(8'h0F, 16'd0, 0, 256);
        hash_chk(8'h0F, 16'd0, 3, 100);

        $display("[5] one changed long word changes the hash");
        hash_req(8'h0F, 16'd0, 256, 256);
        xact(8'h0A, 8'h00, "HASH_MEM before");
        h2 = get64(1);
        w = {56'd0, ~mt[300][7:0]};                          // byte 0 only (mask 0x01), a different value
        pl_clear; put8(8'h0F); put8(8'h01); put16(16'd0); put32(300); put64(w);
        mt[300] = {mt[300][63:8], w[7:0]};
        xact(8'h04, 8'h00, "WR_MEM one byte");
        hash_chk(8'h0F, 16'd0, 256, 256);
        check(get64(1) !== h2, "the hash changed");
        hash_chk(8'h0F, 16'd0, 256, 44);                    // the words before it: unchanged
        check(get64(1) === model_hash(8'h0F, 16'd0, 256, 44), "the part before is the same");

        $display("[6] errors");
        hash_req(8'h0F, 16'd0, 0, 257);
        xact(8'h0A, 8'h06, "HASH_MEM n 257 -> E_ARG");
        hash_req(8'h0F, 16'd0, 8190, 4);
        xact(8'h0A, 8'h05, "HASH_MEM past the end -> E_RANGE");
        check(rp_len == 5 && get32(1) == 32'd2, "E_RANGE index 2");
        hash_req(8'h01, 16'd5, 0, 4);
        xact(8'h0A, 8'h05, "HASH_MEM bad loc -> E_RANGE");
        check(rp_len == 5 && get32(1) == 32'd0, "E_RANGE index 0");
        hash_req(8'h0F, 16'd0, 32'h0080_0000, 1);
        xact(8'h0A, 8'h05, "HASH_MEM addr >= 2^23 -> E_RANGE");
        hash_req(8'h0F, 16'd0, 0, 0);
        xact(8'h0A, 8'h00, "HASH_MEM n 0");
        check(rp_len == 1, "n 0: no body (as RD_MEM)");
        pl_clear; put8(8'h0F); put8(8'h00); put16(16'd0); put32(0); put16(1); put8(8'h00);
        xact(8'h0A, 8'h03, "HASH_MEM len 11 -> E_LEN");
        hash_chk(8'h0F, 16'd0, 9, 9);                       // and it works again

        $display("[7] E_BUSY while the core runs");
        pl_clear; put16(16'd0); put32(32'd40);
        xact(8'h06, 8'h00, "RUN");
        hash_req(8'h0F, 16'd0, 0, 4);
        xact(8'h0A, 8'h04, "HASH_MEM while busy -> E_BUSY");
        n = 0;
        do begin pl_clear; xact(8'h07, 8'h00, "STATUS"); n = n + 1; end while (rp[1] != 8'd0 && n < 400);
        check(rp[1] == 8'd0, "the RUN ended");
        hash_chk(8'h0F, 16'd0, 0, 4);

        $display("[8] pipelined: 8 requests before the answers");
        for (j = 0; j < 8; j = j + 1) begin
            hash_req(8'h0F, 16'd0, 37 * j, 32 + 28 * j);
            send_frame(8'h0A);
        end
        for (j = 0; j < 8; j = j + 1) begin
            expect_resp(8'h0A, 8'h00, "pipelined HASH_MEM");
            check(rp_len == 9 && get64(1) === model_hash(8'h0F, 16'd0, 37 * j, 32 + 28 * j), "pipelined hash");
        end

        pl_clear; xact(8'h07, 8'h00, "STATUS");
        check(get16(13) == 16'd0 && get16(15) == 16'd0 && get16(17) == 16'd0 && get16(19) == 16'd0,
              "no CRC / framing / overrun / timeout errors");
        check(mon_ferr == 0, "no stop-bit errors seen by the monitor");

        $display("checks=%0d errors=%0d", checks, errors);
        if (errors == 0) $display("PASS");
        else             $display("FAIL %0d of %0d checks failed", errors, checks);
        $finish;
    end

    initial begin
        #(300.0e6);
        $display("FAIL watchdog timeout");
        $finish;
    end
endmodule
