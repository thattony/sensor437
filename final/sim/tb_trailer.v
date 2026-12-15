`timescale 1ns / 1ps
// tb_trailer.v - CMV300_LvdsCapture alone: entries per frame, the optional trailer {ts_frame, seq}, then the token.
// Run: cd sim && xvlog ../hdl/CMV300_LvdsCapture.v tb_trailer.v && xelab tb_trailer -snapshot tbt && xsim tbt -R
module tb_trailer;
    reg pclk = 0, clk = 0;
    always #6.25 pclk = ~pclk;          // 80 MHz = 2 x CLK_IN (40 MHz)
    always #4.96 clk = ~clk;            // okClk ~100.8 MHz
    reg wstb = 0;
    always @(posedge pclk) wstb <= ~wstb;
    reg [47:0] words = 0; reg [11:0] ctrl = 12'h080; reg aligned = 1;
    reg acq = 0, trl = 0, clear = 0;
    wire pv, pe, frst; wire [47:0] pd;
    wire [15:0] fc, lrp, lfr, fl; wire [11:0] om, am; wire [23:0] fp; wire fdp; wire [31:0] wm;
    CMV300_LvdsCapture #(.MEAS_WINDOW(1000)) dut (.pclk(pclk), .wstb(wstb), .words(words), .ctrl_word(ctrl), .aligned(aligned),
        .pix_valid(pv), .pix_data(pd), .pix_eof(pe), .fifo_rst(frst), .acq(acq), .trailer_en(trl), .clk(clk), .clear(clear),
        .frame_count(fc), .last_row_pixels(lrp), .last_frame_rows(lfr), .or_mask(om), .and_mask(am), .frame_period(fp),
        .frames_lost(fl), .frame_done_pulse(fdp), .word_meas(wm));
    // one word per wstb: drive on the cycle before wstb goes high
    task word(input [11:0] c, input [47:0] d); begin @(posedge pclk); while (wstb) @(posedge pclk); ctrl <= c; words <= d; @(posedge pclk); end endtask
    localparam N = 6, BURSTS = 3;       // 6 words per burst, 3 bursts = 6 rows
    integer f, b, k, failures = 0;
    task frame(input integer fr); begin
        word(12'h084, 0);                                   // FVAL with nothing yet (FOT-like)
        for (b = 0; b < BURSTS; b = b + 1) begin
            for (k = 0; k < N; k = k + 1) word(12'h087, {12'(fr), 12'(b), 12'(k), 12'hA5A});
            word(12'h084, 0);                               // OH word: LVAL low
        end
        word(12'h080, 0); repeat (6) word(12'h080, 0);      // FVAL low, idle
    end endtask
    // monitor the FIFO side
    integer n_ent = 0, n_frames = 0; reg [47:0] last = 0; reg got_trl = 0; reg [15:0] exp_seq = 0;
    always @(posedge pclk) begin
        if (pv) begin n_ent = n_ent + 1; last = pd; end
        if (pv && pe) begin $display("TB: FAIL valid and token in the same cycle"); failures = failures + 1; end
        if (pe) begin
            n_frames = n_frames + 1;
            if (trl) begin
                if (n_ent != N * BURSTS + 1) begin $display("TB: FAIL frame %0d: %0d entries, want %0d + trailer", n_frames, n_ent, N * BURSTS); failures = failures + 1; end
                else if (last[15:0] != exp_seq) begin $display("TB: FAIL trailer seq %0d, want %0d", last[15:0], exp_seq); failures = failures + 1; end
                else $display("TB: PASS frame %0d: %0d entries + trailer seq %0d, t %0d", n_frames, n_ent - 1, last[15:0], last[47:16]);
            end else begin
                if (n_ent != N * BURSTS) begin $display("TB: FAIL frame %0d: %0d entries, want %0d (no trailer)", n_frames, n_ent, N * BURSTS); failures = failures + 1; end
                else $display("TB: PASS frame %0d: %0d entries, no trailer", n_frames, n_ent);
            end
            exp_seq = exp_seq + 1; n_ent = 0;
        end
    end
    reg [31:0] t_prev = 0;
    initial begin
        repeat (40) word(12'h080, 0);
        acq = 1; repeat (10) word(12'h080, 0);
        frame(0);                                            // no trailer
        trl = 1; repeat (4) word(12'h080, 0);
        for (f = 1; f < 4; f = f + 1) frame(f);              // trailers, seq 1..3, times one frame period apart
        aligned = 1; trl = 0; frame(4);
        repeat (20) @(posedge pclk);
        if (n_frames != 5) begin $display("TB: FAIL %0d tokens, want 5", n_frames); failures = failures + 1; end
        if (lrp != 2 * N) begin $display("TB: FAIL pixels per row counter %0d, want %0d", lrp, 2 * N); failures = failures + 1; end
        if (lfr != 2 * BURSTS) begin $display("TB: FAIL rows counter %0d, want %0d", lfr, 2 * BURSTS); failures = failures + 1; end
        $display("TB: rows %0d, px/row %0d -> %s", lfr, lrp, failures ? "RESULT: FAIL" : "RESULT: ALL PASS");
        $finish;
    end
endmodule
