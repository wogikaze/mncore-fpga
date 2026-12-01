// tb_ux: the RTL of mn_ux (WP39) against the jobs of the unit vectors.
//
// The jobs come from mncore/rtl/fpu/ux/test_ucode.py --stim <file> (the mau / fp / fpalu / bfn vector rows
// as MAU slots, FP ALU jobs and block-float jobs, each with the results the vectors expect; the Python
// run checks the same rows against the vectors). Default file: mncore/sim/tb/ux/fixed/stim.txt (the vectors_fixed rows;
// pre-step writes it from vectors_fixed); +stim=<file> for another.
// Per job: R0..R19 written through the client port, start, the YIELD outputs (block float) and the final
// ZM / FM (MAU) or ZA / FA (FP ALU, block float) compared. Random stalls before yack. An L1BM reduction item
// (kind 5, the rrn vector rows in its lanes) gives its 16 inputs of 128 bits instead of R0..R19 (ev: the long
// word xi = {h, i} a clock after xi, as the L1BM's BSRAM source buffer; EXT = 1) and is compared on
// za[63:0].
// Last line PASS or FAIL.
`timescale 1ns / 1ps
module tb_ux;
    reg clk = 1'b0;
    always #5 clk = ~clk;
    reg rst = 1'b1;

    reg          start = 1'b0;
    reg  [2:0]   kind = 3'd0;
    reg  [31:0]  job = 32'd0;
    wire         busy, done, yield;
    reg          cw_en = 1'b0;
    reg  [4:0]   cw_addr = 5'd0;
    reg  [31:0]  cw_data = 32'd0;
    wire [127:0] za, zm;
    wire [3:0]   fa, fm;
    reg          yack = 1'b0;
    wire [4:0]   xi;
    reg  [127:0] xin [0:15];
    reg  [63:0]  ev_r;
    always @(posedge clk) ev_r <= xi[4] ? xin[xi[3:0]][63:0] : xin[xi[3:0]][127:64];
    mn_ux #(.EXT(1)) dut (
        .clk(clk), .rst(rst), .start(start), .kind(kind), .job(job), .busy(busy), .done(done),
        .cw_en(cw_en), .cw_addr(cw_addr), .cw_data(cw_data), .za(za), .zm(zm), .fa(fa), .fm(fm),
        .yield(yield), .yack(yack), .xi(xi), .ev(ev_r));

    integer    fd, n, i, k, nout, nbad = 0, njobs = 0, seed = 1;
    longint    clocks = 0, t0;
    reg [31:0] r [0:19];
    reg [127:0] eo [0:3];
    reg [127:0] go_ [0:3];
    reg [3:0]  ef;
    integer    ngot;
    string     path;

    initial begin
        if (!$value$plusargs("stim=%s", path)) path = "mncore/sim/tb/ux/fixed/stim.txt";
        void'($value$plusargs("seed=%d", seed));
        fd = $fopen(path, "r");
        if (fd == 0) begin
            $display("FAIL no stimulus file %s", path);
            $finish;
        end
        repeat (3) @(posedge clk);
        @(negedge clk) rst = 1'b0;
        while (!$feof(fd)) begin
            n = $fscanf(fd, "%d %h", kind, job);
            if (n != 2) break;
            if (kind == 3'd5) begin
                for (i = 0; i < 16; i = i + 1) n = $fscanf(fd, "%h", xin[i]);
                for (i = 0; i < 20; i = i + 1) r[i] = 32'd0;
            end else begin
                for (i = 0; i < 20; i = i + 1) n = $fscanf(fd, "%h", r[i]);
            end
            n = $fscanf(fd, "%d", nout);
            for (i = 0; i < nout; i = i + 1) n = $fscanf(fd, "%h", eo[i]);
            n = $fscanf(fd, "%h\n", ef);
            // operands (a reduction: none)
            for (i = 0; i < ((kind == 3'd5) ? 0 : 20); i = i + 1) begin
                @(negedge clk);
                cw_en = 1'b1;
                cw_addr = i[4:0];
                cw_data = r[i];
            end
            @(negedge clk);
            cw_en = 1'b0;
            start = 1'b1;
            @(negedge clk);
            start = 1'b0;
            t0 = clocks;
            ngot = 0;
            while (!done) begin
                if (yield && !yack) begin
                    if (ngot < 4) go_[ngot] = za;
                    ngot = ngot + 1;
                    repeat ($urandom(seed) % 3) @(negedge clk);
                    yack = 1'b1;
                end else begin
                    yack = 1'b0;
                end
                @(negedge clk);
                clocks = clocks + 1;
                if (clocks - t0 > 100000) begin
                    $display("FAIL job %0d did not finish", njobs);
                    $finish;
                end
            end
            yack = 1'b0;
            njobs = njobs + 1;
            k = 0;
            if (kind == 3'd2) begin
                if (ngot != nout) k = 1;
                for (i = 0; i < nout && i < 4; i = i + 1)
                    if (go_[i] !== eo[i]) k = 1;
                if (fa !== ef) k = 1;
            end else if (kind == 3'd0) begin
                if (zm !== eo[0] || fm !== ef) k = 1;
            end else if (kind == 3'd5) begin
                if (za[63:0] !== eo[0][63:0]) k = 1;
            end else begin
                if (za !== eo[0] || fa !== ef) k = 1;
            end
            if (k) begin
                nbad = nbad + 1;
                if (nbad <= 10)
                    $display("MISMATCH job %0d kind %0d job %h: za %h zm %h fa %h fm %h want %h %h (yields %0d)",
                             njobs, kind, job, za, zm, fa, fm, eo[0], ef, ngot);
            end
        end
        $display("tb_ux: %0d jobs, %0d mismatches, %0d clocks in the jobs", njobs, nbad, clocks);
        if (njobs == 0) $display("FAIL no jobs");
        else if (nbad != 0) $display("FAIL %0d mismatches", nbad);
        else $display("PASS");
        $finish;
    end
endmodule
