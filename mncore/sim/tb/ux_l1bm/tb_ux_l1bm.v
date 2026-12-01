// tb_ux_l1bm: WP31's directed L1BM tests (official-emulator results) on mn_l1bm with its reductions on the
// shared unit mn_ux (RRN = 3, WP39), in the configuration of the virtual PEs on the FPGA (N_MAB = 16,
// BS = 1): fixed/m1.tst and fixed/m16.tst of mncore/sim/tb/l1bm; WP45: also fixed/m1.tst on N_MAB = 1 with BS = 1
// (mn_core L1BS = 1: one virtual MAB with the buffers in BSRAM and the reductions on mn_ux). Last line PASS / FAIL.
//   python mncore/tools/simrun.py ux_l1bm
`timescale 1ns/1ps
`default_nettype none
module tb_ux_l1bm;
    reg clk = 1'b0;
    always #5 clk = ~clk;
    reg go = 1'b0;
    wire fin_a, fin_b, fin_c;
    wire [31:0] nt_a, nf_a, nt_b, nf_b, nt_c, nf_c;
    tb_l1bm_env #(.N_MAB(16), .RRN(3), .TESTS("mncore/sim/tb/l1bm/fixed/m1.tst"), .PARG("m1=%s"),
                  .TAG("n16bs-ux/m1"), .BS(1)) u_a (.clk(clk), .go(go), .fin(fin_a), .ntests(nt_a), .nfail(nf_a));
    tb_l1bm_env #(.N_MAB(16), .RRN(3), .TESTS("mncore/sim/tb/l1bm/fixed/m16.tst"), .PARG("m16=%s"),
                  .TAG("n16bs-ux/m16"), .BS(1)) u_b (.clk(clk), .go(go), .fin(fin_b), .ntests(nt_b), .nfail(nf_b));
    tb_l1bm_env #(.N_MAB(1), .RRN(3), .TESTS("mncore/sim/tb/l1bm/fixed/m1.tst"), .PARG("m1=%s"),
                  .TAG("n1bs-ux/m1"), .BS(1)) u_c (.clk(clk), .go(go), .fin(fin_c), .ntests(nt_c), .nfail(nf_c));
    initial begin
        #20 go = 1'b1;
        wait (fin_a);
        wait (fin_b);
        wait (fin_c);
        $display("N_MAB = 16, RRN = 3 (mn_ux), BS = 1: %0d tests (fixed/m1.tst + fixed/m16.tst), %0d failed",
                 nt_a + nt_b, nf_a + nf_b);
        $display("N_MAB = 1 , RRN = 3 (mn_ux), BS = 1: %0d tests (fixed/m1.tst), %0d failed", nt_c, nf_c);
        if (nf_a == 0 && nf_b == 0 && nf_c == 0 && nt_a > 0 && nt_b > 0 && nt_c > 0) $display("PASS");
        else $display("FAIL L1BM with the reductions on mn_ux");
        $finish;
    end
endmodule
`default_nettype wire
