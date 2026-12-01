`timescale 1ns/1ps
// tb_hash_mem: behavioural memory on the core side of brd_host_if (PROTOCOL.md section 5) for tb_board_hash
// (WP44), with the handshakes of a slow core: mr_ready / mw_ready drop at random, and an accepted read
// answers in the same clock or 1 .. 4 clocks later (the same-clock answer exercises S_RREQ's direct path).
//   space 0x0F TEST: 8192 long words at loc 0, byte mask
//   space 0x01:      2048 long words at each loc 0 .. 3 (another space and other locations)
// Anything else (or loc / address out of range) is rejected with mw_err / mr_err.
module tb_hash_mem #(
    parameter SEED = 1
) (
    input  wire        clk,
    input  wire        rst,
    input  wire        mw_valid,
    output reg         mw_ready,
    output wire        mw_err,
    input  wire [7:0]  mw_space,
    input  wire [15:0] mw_loc,
    input  wire [22:0] mw_addr,
    input  wire [63:0] mw_data,
    input  wire [7:0]  mw_mask,
    input  wire        mr_valid,
    output reg         mr_ready,
    output wire        mr_err,
    input  wire [7:0]  mr_space,
    input  wire [15:0] mr_loc,
    input  wire [22:0] mr_addr,
    output wire        mr_rsp_valid,
    output wire [63:0] mr_rsp_data
);
    reg [63:0] test [0:8191];
    reg [63:0] lm   [0:4*2048-1];
    integer i;
    initial begin
        for (i = 0; i < 8192; i = i + 1) test[i] = 64'd0;
        for (i = 0; i < 4 * 2048; i = i + 1) lm[i] = 64'd0;
    end

    function ok_at(input [7:0] sp, input [15:0] loc, input [22:0] a);
        ok_at = (sp == 8'h0F && loc == 16'd0 && a < 23'd8192) ||
                (sp == 8'h01 && loc < 16'd4 && a < 23'd2048);
    endfunction

    assign mw_err = !ok_at(mw_space, mw_loc, mw_addr);
    assign mr_err = !ok_at(mr_space, mr_loc, mr_addr);

    function [63:0] rd_at(input [7:0] sp, input [15:0] loc, input [22:0] a);
        rd_at = (sp == 8'h0F) ? test[a[12:0]] : lm[{loc[1:0], a[10:0]}];
    endfunction

    // the ready lines: random, 3 of 4 clocks
    integer seed = SEED;
    always @(posedge clk) begin
        if (rst) begin
            mw_ready <= 1'b0;
            mr_ready <= 1'b0;
        end else begin
            mw_ready <= ($random(seed) & 3) != 0;
            mr_ready <= ($random(seed) & 3) != 0;
        end
    end

    // writes
    reg [63:0] bm;
    always @(posedge clk) begin
        if (!rst && mw_valid && mw_ready && !mw_err) begin
            bm = {{8{mw_mask[7]}}, {8{mw_mask[6]}}, {8{mw_mask[5]}}, {8{mw_mask[4]}},
                  {8{mw_mask[3]}}, {8{mw_mask[2]}}, {8{mw_mask[1]}}, {8{mw_mask[0]}}};
            if (mw_space == 8'h0F) test[mw_addr[12:0]] <= (test[mw_addr[12:0]] & ~bm) | (mw_data & bm);
            else lm[{mw_loc[1:0], mw_addr[10:0]}] <= (lm[{mw_loc[1:0], mw_addr[10:0]}] & ~bm) | (mw_data & bm);
        end
    end

    // reads: the latency of each accepted read is drawn when it is accepted (0 = the same clock)
    wire        acc = mr_valid && mr_ready && !mr_err;
    reg  [2:0]  lat_next;
    reg  [2:0]  wait_q;
    reg         pend;
    reg  [63:0] pdata;
    always @(posedge clk) begin
        if (rst) lat_next <= 3'd0;
        else     lat_next <= $random(seed) % 5;
    end
    wire now = acc && lat_next == 3'd0;
    always @(posedge clk) begin
        if (rst) begin
            pend   <= 1'b0;
            wait_q <= 3'd0;
            pdata  <= 64'd0;
        end else if (acc && !now) begin
            pend   <= 1'b1;
            wait_q <= lat_next - 3'd1;
            pdata  <= rd_at(mr_space, mr_loc, mr_addr);
        end else if (pend) begin
            if (wait_q == 3'd0) pend <= 1'b0;
            else wait_q <= wait_q - 3'd1;
        end
    end
    assign mr_rsp_valid = now || (pend && wait_q == 3'd0);
    assign mr_rsp_data  = now ? rd_at(mr_space, mr_loc, mr_addr) : pdata;

    // brd_host_if keeps one read in flight
    always @(posedge clk) begin
        if (!rst && acc && pend && !(wait_q == 3'd0))
            $display("tb_hash_mem: ERROR a read while another is in flight");
    end
endmodule
