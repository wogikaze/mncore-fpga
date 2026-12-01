// mn_m4l2_harness: the lint / synth top of the unit m4l2 (WP45): mn_core in the configuration of the M3 board
// design (mncore/fpga/top_m3: 64 virtual PEs, N_MAB = 16, LM_AW = 11, the L1BM / L2BM / MV units, the shared unit
// mn_ux with UX = 3, DAR = 0, SDCLR) with the L2BM in the SDRAM (L2SD = 1, L2_AW = 15: the chip's 32,768 long words
// at 0xB0000) and the L1BM of 2,048 long words (L1_AW = 11), with its ports passed through.
`default_nettype none
module mn_m4l2_harness #(
    parameter N_MAB   = 16,
    parameter LM_AW   = 11,
    parameter UX      = 3,
    parameter L2SD    = 1,
    parameter L2_AW   = 15,
    parameter L1_AW   = 11,
    parameter L2_DAR  = 0,
    parameter SDCLR   = 1,
    parameter L1BS    = 0            // 1: the L1BM unit's buffers in BSRAM also with one MAB (N_MAB = 1)
) (
    input  wire         clk,
    input  wire         rst,
    input  wire         mw_valid,
    output wire         mw_ready,
    output wire         mw_err,
    input  wire [7:0]   mw_space,
    input  wire [15:0]  mw_loc,
    input  wire [22:0]  mw_addr,
    input  wire [63:0]  mw_data,
    input  wire [7:0]   mw_mask,
    input  wire         mr_valid,
    output wire         mr_ready,
    output wire         mr_err,
    input  wire [7:0]   mr_space,
    input  wire [15:0]  mr_loc,
    input  wire [22:0]  mr_addr,
    output wire         mr_rsp_valid,
    output wire [63:0]  mr_rsp_data,
    input  wire         run_start,
    input  wire [15:0]  run_pc,
    input  wire [31:0]  run_count,
    output wire         core_busy,
    output wire [7:0]   core_reason,
    output wire [31:0]  core_info,
    output wire [15:0]  core_pc,
    output wire [31:0]  core_steps,
    output wire [16:0]  core_trap,
    output wire         sd_req_valid,
    input  wire         sd_req_ready,
    output wire         sd_req_we,
    output wire [22:0]  sd_req_addr,
    output wire [63:0]  sd_req_wdata,
    output wire [7:0]   sd_req_wmask,
    input  wire         sd_rsp_valid,
    input  wire [63:0]  sd_rsp_rdata,
    input  wire         sd_err_addr,
    output wire         unit_busy,
    output wire         unit_err
);
    mn_core #(.IMEM_AW(9), .IMEM_RD(0), .LM_AW(LM_AW), .GRF_AW(8), .CLEAR(1), .FPALU(1), .MAU(1),
              .N_PE(4), .BFN(1), .MAT(0), .M2(1), .L1_RRN(2), .L2_RRN(2), .L2_DAR(L2_DAR), .REPLICA(0),
              .SDCLR(SDCLR), .VPE(1), .N_MAB(N_MAB), .UX(UX), .L2SD(L2SD), .L2_AW(L2_AW), .L1_AW(L1_AW),
              .L1BS(L1BS)) u_core (
        .clk(clk), .rst(rst),
        .mw_valid(mw_valid), .mw_ready(mw_ready), .mw_err(mw_err), .mw_space(mw_space),
        .mw_loc(mw_loc), .mw_addr(mw_addr), .mw_data(mw_data), .mw_mask(mw_mask),
        .mr_valid(mr_valid), .mr_ready(mr_ready), .mr_err(mr_err), .mr_space(mr_space),
        .mr_loc(mr_loc), .mr_addr(mr_addr), .mr_rsp_valid(mr_rsp_valid), .mr_rsp_data(mr_rsp_data),
        .run_start(run_start), .run_pc(run_pc), .run_count(run_count),
        .core_busy(core_busy), .core_reason(core_reason), .core_info(core_info),
        .core_pc(core_pc), .core_steps(core_steps), .core_trap(core_trap),
        .sd_req_valid(sd_req_valid), .sd_req_ready(sd_req_ready), .sd_req_we(sd_req_we),
        .sd_req_addr(sd_req_addr), .sd_req_wdata(sd_req_wdata), .sd_req_wmask(sd_req_wmask),
        .sd_rsp_valid(sd_rsp_valid), .sd_rsp_rdata(sd_rsp_rdata), .sd_err_addr(sd_err_addr),
        .unit_busy(unit_busy), .unit_err(unit_err));
endmodule
`default_nettype wire
