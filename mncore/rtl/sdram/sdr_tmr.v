// sdr_tmr: down-counter for one SDRAM timing constraint, with a registered "ok" flag.
// load at the edge of cycle t with val = gap - 1  ->  ok is 1 again from cycle t + gap on.
//
// WP47: MAXV is the largest value ever loaded (default 2**W - 1, the counter of before). The counter has
// only the bits MAXV needs (val's upper bits must be 0), and the decrement is written as logic, not as a
// subtraction: yosys would make a carry chain of every one, which nextpnr counts with about 1.9 extra LUT4
// each (contract 06 section 6). The behaviour is the same for every value loaded.
`default_nettype none

module sdr_tmr #(
    parameter integer W    = 5,
    parameter integer MAXV = (1 << W) - 1
) (
    input  wire         clk,
    input  wire         rst,
    input  wire         load,
    /* verilator lint_off UNUSEDSIGNAL */   // the bits above MAXV's are 0
    input  wire [W-1:0] val,
    /* verilator lint_on UNUSEDSIGNAL */
    output reg          ok
);
    function integer nbits;              // bits of v (at least 1)
        input integer v;
        integer b;
        begin
            b = 1;
            while ((v >> b) != 0) b = b + 1;
            nbits = b;
        end
    endfunction
    localparam integer CW = (nbits(MAXV) < W) ? nbits(MAXV) : W;

    function [CW-1:0] dec;               // x - 1 as logic (a borrow chain of AND gates)
        input [CW-1:0] x;
        integer i;
        reg b;
        begin
            b = 1'b1;
            for (i = 0; i < CW; i = i + 1) begin
                dec[i] = x[i] ^ b;
                b = b & ~x[i];
            end
        end
    endfunction

    localparam [CW-1:0] ONE = 1;
    wire [CW-1:0] v = val[CW-1:0];
    reg  [CW-1:0] c;
    always @(posedge clk) begin
        if (rst) begin
            c  <= {CW{1'b0}};
            ok <= 1'b1;
        end else if (load) begin
            c  <= v;
            ok <= (v == {CW{1'b0}});
        end else if (!ok) begin
            c  <= dec(c);
            ok <= (c == ONE);
        end
    end
endmodule

`default_nettype wire
