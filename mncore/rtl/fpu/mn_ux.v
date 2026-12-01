// mn_ux: the micro-coded shared execution unit of M3 (WP39).
//
// One small 32-bit datapath runs, as microcode, the MAU vector slots (mn_mau_vec), the FP ALU
// instructions (mn_fp_alu), the block-float conversion of a MAB (mn_fp_alu_bfn), the integer ALU
// instructions (mn_alu_int) and, with EXT = 1, the L1BM reductions (mn_l1bm_rrn), with the same results bit
// for bit (rtl/fpu/SPEC.md and the units' vectors). The microcode and the definition of every micro-instruction are
// in mncore/rtl/fpu/ux/ (ux.py: ISA, assembler, reference simulator; ucode.py: the programs); the ROM
// module mn_ux_rom is generated from them (gen_rom.py).
//
// Datapath (one micro-instruction per clock):
//   R[0..31]  32-bit registers, LUT RAM with two asynchronous read ports (A, B)
//   A         R[ra], R[ra + X], or the half X[0] (0: bits 31:16, 1: bits 15:0) of R[ra + (X >> 1)]
//   B         R[rb], imm, imm << 16, P, J, 0, EV[63:32], EV[31:0]
//   ALU       MOV ADD ADC SUB SBC RSB RSC AND OR XOR ANDN; FSR / FSL ({A, B} >> n / << n, n = amt or K,
//             0..32); LZC; RSQ (the rsqrt mantissa table)
//   MUL       P = A half * B half (16 x 16, one DSP with registers before and after: P is the product of
//             the MUL two clocks earlier)
//   flags     Z N C (fe), S (sticky, so); K (6 bits), X (5 bits) from SETK / SETX
//   external  EXT = 1: xi (5 bits, SETI) is an output, ev the client's answer to xi a clock later (a BSRAM
//             read), latched every clock (EV): the value of an index set by SETI is operand B three clocks
//             later
//   results   ZA / ZM (4 words each), FA / FM (4 bits each) from WZ / WF
//   sequencer next = pc + 1, tgt (branch on the flags after the instruction, or on J[amt]), tgt +
//             res[4:0] (DISP), CALL / RET (two-entry stack)
// The ROM is a synchronous memory: its address is the next pc, so the instruction executed in a clock
// is the one whose address was computed in the clock before.
//
// Client interface:
//   start / kind / job: while idle (busy = 0), run the job of kind k (entry address k of the ROM) with
//     J = job; done pulses after its DONE.
//   cw_*: while idle, write R[cw_addr] (the operands of the next job).
//   za / zm / fa / fm: the results (held until the next job writes them).
//   yield: the engine waits at a YIELD (za holds an output of the job) until yack.
// ROM_AW: the ROM address width (the microcode length, gen_rom.py). EXT: 1 the external value port (the
// reductions, kind 5), 0 none (EV = 0, xi = 0).
`default_nettype none
module mn_ux #(
    parameter ROM_AW = 11,
    parameter EXT    = 0
) (
    input  wire         clk,
    input  wire         rst,
    input  wire         start,
    input  wire [2:0]   kind,
    input  wire [31:0]  job,
    output reg          busy,
    output reg          done,
    input  wire         cw_en,
    input  wire [4:0]   cw_addr,
    input  wire [31:0]  cw_data,
    output reg  [127:0] za,
    output reg  [127:0] zm,
    output reg  [3:0]   fa,
    output reg  [3:0]   fm,
    output wire         yield,
    input  wire         yack,
    output wire [4:0]   xi,
    input  wire [63:0]  ev
);
    // ------------------------------------------------------------------ micro-instruction fields
    // (ux.py FIELDS; amt shares the bits of imm[5:0])
    wire [62:0] q;
    wire [4:0]  q_opc  = q[62:58];
    wire [4:0]  q_rd   = q[57:53];
    wire [4:0]  q_ra   = q[52:48];
    wire [4:0]  q_rb   = q[47:43];
    wire        q_xd   = q[42];
    wire [1:0]  q_am   = q[41:40];
    wire [2:0]  q_bsel = q[39:37];
    wire        q_we   = q[36];
    wire        q_fe   = q[35];
    wire [1:0]  q_so   = q[34:33];
    wire        q_ka   = q[32];
    wire [4:0]  q_cond = q[31:27];
    wire [10:0] q_tgt  = q[26:16];
    wire [15:0] q_imm  = q[15:0];
    wire [5:0]  q_amt  = q[5:0];

    /* verilator lint_off UNUSEDPARAM */
    // (O_NOP, C_SEQ: the encodings of "nothing", for reference)
    localparam [4:0] O_NOP = 5'd0, O_MOV = 5'd1, O_ADD = 5'd2, O_ADC = 5'd3, O_SUB = 5'd4, O_SBC = 5'd5,
                     O_RSB = 5'd6, O_RSC = 5'd7, O_AND = 5'd8, O_OR = 5'd9, O_XOR = 5'd10, O_ANDN = 5'd11,
                     O_FSR = 5'd12, O_FSL = 5'd13, O_LZC = 5'd14, O_MUL = 5'd15, O_SETK = 5'd16,
                     O_SETX = 5'd17, O_WZ = 5'd18, O_WF = 5'd19, O_RSQ = 5'd20, O_DONE = 5'd21,
                     O_YIELD = 5'd22, O_SETI = 5'd23;
    localparam [4:0] C_SEQ = 5'd0, C_JMP = 5'd1, C_Z = 5'd2, C_NZ = 5'd3, C_C = 5'd4, C_NC = 5'd5,
                     C_N = 5'd6, C_NN = 5'd7, C_S = 5'd8, C_NS = 5'd9, C_JB = 5'd10, C_NJB = 5'd11,
                     C_CALL = 5'd12, C_RET = 5'd13, C_DISP = 5'd14, C_XZ = 5'd15, C_NXZ = 5'd16;
    /* verilator lint_on UNUSEDPARAM */

    // ------------------------------------------------------------------ state
    reg  [ROM_AW-1:0] pc;          // address of q
    reg  [31:0] J;
    reg         fZ, fC, fN, fS;
    reg  [5:0]  K;
    reg  [4:0]  X;
    reg  [ROM_AW-1:0] stk0, stk1;
    reg  [15:0] mia, mib;          // the DSP's input registers
    wire [31:0] P;

    wire hold = (q_opc == O_YIELD) & ~yack;       // waiting at a YIELD
    wire run  = busy & ~hold;                       // q executes in this clock
    assign yield = busy & (q_opc == O_YIELD);

    // ------------------------------------------------------------------ register file
    wire [4:0]  xa   = (q_am == 2'd2) ? {1'b0, X[4:1]} : X;
    wire [4:0]  ra_e = (q_am == 2'd0) ? q_ra : q_ra + xa;
    wire [4:0]  rd_e = q_xd ? q_rd + X : q_rd;
    wire [31:0] rf_a, rf_b;
    reg  [31:0] res;
    wire        rf_we = busy ? (run & q_we) : cw_en;
    wire [4:0]  rf_wa = busy ? rd_e : cw_addr;
    wire [31:0] rf_wd = busy ? res : cw_data;
    mn_ram_lut #(.W(32), .AW(5), .NR(2)) u_rf (
        .clk(clk), .we(rf_we), .waddr(rf_wa), .wdata(rf_wd),
        .raddr({q_rb, ra_e}), .rdata({rf_b, rf_a}));

    wire [31:0] A = (q_am != 2'd2) ? rf_a : (X[0] ? {16'd0, rf_a[15:0]} : {16'd0, rf_a[31:16]});
    wire [63:0] evq;
    reg  [31:0] B;
    always @* begin
        case (q_bsel)
            3'd0:    B = rf_b;
            3'd1:    B = {16'd0, q_imm};
            3'd2:    B = {q_imm, 16'd0};
            3'd3:    B = P;
            3'd4:    B = J;
            3'd6:    B = evq[63:32];
            3'd7:    B = evq[31:0];
            default: B = 32'd0;
        endcase
    end

    // ------------------------------------------------------------------ external value (EXT)
    generate
        if (EXT != 0) begin : g_ext
            reg [4:0]  xi_q;
            reg [63:0] ev_q;
            always @(posedge clk) begin
                ev_q <= ev;
                if (run & (q_opc == O_SETI)) xi_q <= B[4:0];
            end
            assign xi  = xi_q;
            assign evq = ev_q;
        end else begin : g_noext
            assign xi  = 5'd0;
            assign evq = 64'd0;
            /* verilator lint_off UNUSEDSIGNAL */
            wire unused_ev = ^ev;
            /* verilator lint_on UNUSEDSIGNAL */
        end
    endgenerate

    // ------------------------------------------------------------------ ALU
    // adder: ADD / ADC A + B, SUB / SBC A + ~B, RSB / RSC ~A + B; carry-in 1 (SUB, RSB), C (ADC, SBC,
    // RSC), 0 (ADD)
    wire        is_ar = (q_opc >= O_ADD) & (q_opc <= O_RSC);
    wire        inv_a = (q_opc == O_RSB) | (q_opc == O_RSC);
    wire        inv_b = (q_opc == O_SUB) | (q_opc == O_SBC);
    wire        cin   = (q_opc == O_SUB) | (q_opc == O_RSB) |
                        (fC & ((q_opc == O_ADC) | (q_opc == O_SBC) | (q_opc == O_RSC)));
    wire [32:0] sum   = {1'b0, A ^ {32{inv_a}}} + {1'b0, B ^ {32{inv_b}}} + {32'd0, cin};

    // funnel shifter: ({A, B} >> n)[31:0], n = 0..32 (FSL: 32 - n). The large steps first, each as wide as
    // the later ones need; n = 32 gives A.
    wire [5:0]  n_in  = q_ka ? K : q_amt;
    wire [5:0]  n_sh  = (q_opc == O_FSL) ? (6'd32 - n_in) : n_in;
    wire [46:0] sv1   = n_sh[4] ? {A[30:0], B[31:16]} : {A[14:0], B};
    wire [38:0] sv2   = n_sh[3] ? sv1[46:8] : sv1[38:0];
    wire [34:0] sv3   = n_sh[2] ? sv2[38:4] : sv2[34:0];
    wire [32:0] sv4   = n_sh[1] ? sv3[34:2] : sv3[32:0];
    wire [31:0] sv5   = n_sh[0] ? sv4[32:1] : sv4[31:0];
    wire [31:0] shres = n_sh[5] ? A : sv5;

    // leading zeros of a word (32 for 0), as a tree (the lowest bit of each level is not needed: v != 0)
    /* verilator lint_off UNUSEDSIGNAL */
    function [5:0] lzc32(input [31:0] v);
        reg [15:0] h;
        reg [7:0]  b;
        reg [3:0]  c;
        reg        z4, z3, z2, z1;
        begin
            z4 = (v[31:16] == 16'd0);
            h  = z4 ? v[15:0] : v[31:16];
            z3 = (h[15:8] == 8'd0);
            b  = z3 ? h[7:0] : h[15:8];
            z2 = (b[7:4] == 4'd0);
            c  = z2 ? b[3:0] : b[7:4];
            z1 = (c[3:2] == 2'd0);
            lzc32 = (v == 32'd0) ? 6'd32 : {1'b0, z4, z3, z2, z1, ~(z1 ? c[1] : c[3])};
        end
    endfunction
    /* verilator lint_on UNUSEDSIGNAL */

    reg [4:0] rsq;
    always @* begin
        case (A[4:0])
            5'h00: rsq = 5'd13; 5'h01: rsq = 5'd11; 5'h02: rsq = 5'd10; 5'h03: rsq = 5'd9;
            5'h04: rsq = 5'd8;  5'h05: rsq = 5'd7;  5'h06: rsq = 5'd6;  5'h07: rsq = 5'd5;
            5'h08: rsq = 5'd4;  5'h09: rsq = 5'd4;  5'h0a: rsq = 5'd3;  5'h0b: rsq = 5'd2;
            5'h0c: rsq = 5'd2;  5'h0d: rsq = 5'd1;  5'h0e: rsq = 5'd1;  5'h0f: rsq = 5'd0;
            5'h10: rsq = 5'd31; 5'h11: rsq = 5'd30; 5'h12: rsq = 5'd28; 5'h13: rsq = 5'd26;
            5'h14: rsq = 5'd25; 5'h15: rsq = 5'd23; 5'h16: rsq = 5'd22; 5'h17: rsq = 5'd21;
            5'h18: rsq = 5'd20; 5'h19: rsq = 5'd19; 5'h1a: rsq = 5'd18; 5'h1b: rsq = 5'd17;
            5'h1c: rsq = 5'd16; 5'h1d: rsq = 5'd15; 5'h1e: rsq = 5'd14; default: rsq = 5'd13;
        endcase
    end

    always @* begin
        case (q_opc)
            O_MOV:                          res = B;
            O_ADD, O_ADC, O_SUB, O_SBC,
            O_RSB, O_RSC:                   res = sum[31:0];
            O_AND:                          res = A & B;
            O_OR:                           res = A | B;
            O_XOR:                          res = A ^ B;
            O_ANDN:                         res = A & ~B;
            O_FSR, O_FSL:                   res = shres;
            O_LZC:                          res = {26'd0, lzc32(A)};
            O_RSQ:                          res = {27'd0, rsq};
            default:                        res = 32'd0;
        endcase
    end

    // flags after this instruction (the branch condition uses them)
    wire nZ = q_fe ? (res == 32'd0) : fZ;
    wire nN = q_fe ? res[31] : fN;
    wire nC = (q_fe & is_ar) ? sum[32] : fC;
    wire nS = (q_so == 2'd1) ? (fS | (res != 32'd0)) : (q_so == 2'd2) ? (res != 32'd0) :
              (q_so == 2'd3) ? 1'b0 : fS;

    // ------------------------------------------------------------------ sequencer
    reg cond_t;
    always @* begin
        case (q_cond)
            C_JMP, C_CALL: cond_t = 1'b1;
            C_Z:           cond_t = nZ;
            C_NZ:          cond_t = ~nZ;
            C_C:           cond_t = nC;
            C_NC:          cond_t = ~nC;
            C_N:           cond_t = nN;
            C_NN:          cond_t = ~nN;
            C_S:           cond_t = nS;
            C_NS:          cond_t = ~nS;
            C_JB:          cond_t = J[q_amt[4:0]];
            C_NJB:         cond_t = ~J[q_amt[4:0]];
            C_XZ:          cond_t = (X == 5'd0);
            C_NXZ:         cond_t = (X != 5'd0);
            default:       cond_t = 1'b0;
        endcase
    end
    wire [ROM_AW-1:0] pc_inc = pc + 1'b1;
    wire [ROM_AW-1:0] tgt    = q_tgt[ROM_AW-1:0];
    wire [ROM_AW-1:0] pc_nx  = (q_cond == C_RET) ? stk0 :
                               (q_cond == C_DISP) ? tgt + {{(ROM_AW-5){1'b0}}, res[4:0]} :
                               cond_t ? tgt : pc_inc;
    wire              go     = ~busy & start;
    wire [ROM_AW-1:0] addr   = go ? {{(ROM_AW-3){1'b0}}, kind} : run ? pc_nx : pc;
    mn_ux_rom u_rom (.clk(clk), .addr(addr), .q(q));

    // ------------------------------------------------------------------ DSP: P = mia * mib, registered
    mn_mul_pipe #(.WA(16), .WB(16), .TW(18), .IREG(0), .PREG(0), .LVLS(0)) u_mul (
        .clk(clk), .ce(1'b1), .a(mia), .b(mib), .p(P));

    // ------------------------------------------------------------------ registers
    wire [1:0] wz_w = q_imm[1:0] + (q_xd ? (q_imm[3] ? X[2:1] : X[1:0]) : 2'd0);
    always @(posedge clk) begin
        pc <= addr;
        if (rst) begin
            busy <= 1'b0;
            done <= 1'b0;
        end else begin
            done <= 1'b0;
            if (go) begin
                busy <= 1'b1;
                J    <= job;
            end else if (run & (q_opc == O_DONE)) begin
                busy <= 1'b0;
                done <= 1'b1;
            end
        end
        if (run) begin
            fZ <= nZ;
            fN <= nN;
            fC <= nC;
            fS <= nS;
            if (q_opc == O_SETK) K <= B[5:0];
            if (q_opc == O_SETX) X <= (q_xd ? X : 5'd0) + B[4:0];
            if (q_opc == O_MUL) begin
                mia <= q_amt[1] ? A[31:16] : A[15:0];
                mib <= q_amt[0] ? B[31:16] : B[15:0];
            end
            if (q_cond == C_CALL) begin
                stk0 <= pc_inc;
                stk1 <= stk0;
            end else if (q_cond == C_RET) begin
                stk0 <= stk1;
            end
            if (q_opc == O_WZ) begin
                if (q_imm[2]) zm[127 - 32 * wz_w -: 32] <= A;
                else          za[127 - 32 * wz_w -: 32] <= A;
            end
            if (q_opc == O_WF) begin
                if (q_imm[0]) fm <= A[3:0];
                else          fa <= A[3:0];
            end
        end
    end

`ifndef SYNTHESIS
    always @(posedge clk) begin
        if (run && (q_opc == O_FSR || q_opc == O_FSL) && n_in > 6'd32)
            $display("mn_ux: ERROR shift amount %0d at %0d", n_in, pc);
        if (run && q_opc > O_SETI)
            $display("mn_ux: ERROR bad opcode %0d at %0d", q_opc, pc);
    end
`endif
endmodule
`default_nettype wire
