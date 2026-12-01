// tb_ux_l2bm: WP32's directed L2BM tests (official-emulator results) on mn_l2bm N_L1B = 1 with its reductions
// on the shared unit mn_ux (RRN = 3, WP39): fixed/l1.tst of mncore/sim/tb/l2bm. Last line PASS / FAIL.
//   python mncore/tools/simrun.py ux_l2bm
`timescale 1ns/1ps
`default_nettype none
module tb_ux_l2bm;
    reg clk = 1'b0;
    always #5 clk = ~clk;
    reg go = 1'b0;
    wire fin;
    wire [31:0] nt, nf;
    tb_l2bm_env #(.N_L1B(1), .RRN(3), .DAR(1), .TESTS("mncore/sim/tb/l2bm/fixed/l1.tst"), .PARG("l1=%s"),
                  .TAG("b1-ux/l1")) u_e (.clk(clk), .go(go), .fin(fin), .ntests(nt), .nfail(nf));
    initial begin
        #20 go = 1'b1;
        wait (fin);
        $display("N_L1B = 1, RRN = 3 (mn_ux): %0d tests (fixed/l1.tst), %0d failed", nt, nf);
        if (nf == 0 && nt > 0) $display("PASS");
        else $display("FAIL L2BM with the reductions on mn_ux");
        $finish;
    end
endmodule
`default_nettype wire
