`timescale 1ns / 1ps
//============================================================================
// CMV300_Lvds.v - LVDS receiver for the CMV300 (Final Project Part 1a)
//
//   CMV300.pdf §4.1: four data lanes + one control lane + a DDR clock. Every
//   CLK_IN period each lane sends one 12-bit word, LSB first; the clock runs at
//   6 x CLK_IN (DDR: 12 bits per CLK_IN period). 40 MHz CLK_IN -> 480 Mbit/s
//   per lane, 240 MHz LVDS clock; 25 MHz -> 300 Mbit/s, 150 MHz.
//
//   Per lane:  IBUFDS -> IDELAYE2 (VAR_LOAD, 78.125 ps taps, 32 of them) ->
//              ISERDESE2 (NETWORKING, DDR, 6 bits per CLKDIV cycle).
//   Clock:     IBUFDS -> BUFIO (ISERDES CLK) and BUFR / 3 (CLKDIV = pclk).
//              pclk = 2 x CLK_IN, so a 12-bit word takes two pclk cycles;
//              `tick` marks every second cycle and a word is taken there.
//
//   Word alignment (the stream carries no word boundary):
//     every lane keeps the last 42 received bits (7 chunks of 6). A word is a
//     12-bit window of that history; finding the window start is alignment.
//     - control lane: the start is searched in positions 12..23 (12 choices,
//       one per bit) until the idle control word 0x080 (only bit 7 set,
//       §4.1.5) is seen LOCK_N times in a row.
//     - data lanes: the start is searched in positions s_ctrl-6 .. s_ctrl+5
//       until the training pattern (regs 61/62, WireIn 0x07[27:16]) is seen
//       LOCK_N times in a row, only on words where the control lane says DVAL
//       = 0 (the sensor sends the training pattern whenever no pixel is valid).
//       Keeping every data lane within +/-6 bits of the control lane makes all
//       five lanes give the SAME word index on the same tick, whatever the
//       lane-to-lane skew (Fig. 24: up to ~1 ns) and the IDELAY taps.
//     - a locked lane stays locked; four bad words in a row (control: a word
//       that is not 0000_10xx_xxxx; data: training pattern expected but not
//       seen) drop it back to the search, unless the alignment is frozen
//       (WireIn 0x07[9], used by the eye scan).
//
//   Eye scan support: for every lane, out of each 255 evaluated words, how
//   many were ANY rotation of the expected word (alignment-independent:
//   a stable word = the sample point is inside the eye; a word that changes
//   from one evaluation to the next = the sample point sits on a transition).
//
//   Host interface (okClk): WireIn 0x07 = cfg, TriggerIn 0x41[9] = tap_load,
//   [10] = realign; WireOut 0x2F = status (bit map in CMV300_Subsystem.v).
//============================================================================
module CMV300_Lvds #(
    parameter         DIFF_TERM = "TRUE",   // on-chip 100 ohm termination (bank 34 at 2.5 V)
    parameter integer TAP_INIT  = 10,       // IDELAY tap after configuration
    parameter integer LOCK_N    = 16,       // consecutive good words that lock a lane
    parameter         Q_OLDEST_IS_Q6 = 1    // ISERDESE2: Q6 holds the first bit received of a 6-bit chunk
)(
    // pads
    input  wire        lv_clk_p, lv_clk_n,
    input  wire [3:0]  lv_d_p, lv_d_n,
    input  wire        lv_ctrl_p, lv_ctrl_n,
    input  wire        clk200,               // IDELAYCTRL reference, 200 MHz
    // host side (okClk)
    input  wire        clk,
    input  wire [31:0] cfg,                  // [4:0] tap, [7:5] lane, [8] reverse, [9] freeze, [27:16] training pattern,
                                             // [29:28] judge mode (data lanes), [30] eye-scan counts exact words,
                                             // [31] diag select (0: miss count, 1: control word at the last miss)
    input  wire        tap_load,             // pulse: load cfg tap into lane cfg[7:5]
    input  wire        realign,              // pulse: BUFR clear + ISERDES reset + new search
    output reg  [31:0] status,
    output reg  [15:0] diag = 16'd0,         // selected data lane: training misses while locked, or the control word at the last one
    // word stream (pclk domain)
    output wire        pclk,
    output reg         wstb = 1'b0,          // one pclk cycle per word period
    output reg  [47:0] words = 48'd0,        // {Out4, Out3, Out2, Out1}, each 12 bits as sent (LSB first on the wire)
    output reg  [11:0] ctrl_word = 12'd0,    // control lane: [0] DVAL, [1] LVAL, [2] FVAL, [7] = 1
    output reg         aligned = 1'b0        // all five lanes locked
);
    //------------------------------------------------------------------------
    // IDELAYCTRL (one per clock region with IDELAYs; reset after configuration)
    //------------------------------------------------------------------------
    reg  [5:0] idc_cnt = 6'd0;
    always @(posedge clk200) if (!idc_cnt[5]) idc_cnt <= idc_cnt + 6'd1;
    wire idc_rdy;
    (* IODELAY_GROUP = "cmv300_lvds" *)
    IDELAYCTRL u_idelayctrl (.REFCLK(clk200), .RST(~idc_cnt[5]), .RDY(idc_rdy));

    //------------------------------------------------------------------------
    // Realign: stretch the okClk pulse, use it as BUFR CLR and async reset of the pclk logic
    //------------------------------------------------------------------------
    reg [5:0] ra_cnt = 6'd0;
    always @(posedge clk) if (realign) ra_cnt <= 6'd63; else if (ra_cnt != 6'd0) ra_cnt <= ra_cnt - 6'd1;
    reg bufr_clr = 1'b0;
    always @(posedge clk) bufr_clr <= (ra_cnt != 6'd0);

    //------------------------------------------------------------------------
    // Clock: IBUFDS -> BUFIO (serial clock) + BUFR /3 (word-half clock)
    //------------------------------------------------------------------------
    wire clk_ib, clk_io;
    IBUFDS #(.DIFF_TERM(DIFF_TERM), .IOSTANDARD("LVDS_25")) u_ib_clk (.I(lv_clk_p), .IB(lv_clk_n), .O(clk_ib));
    BUFIO u_bufio (.I(clk_ib), .O(clk_io));
    BUFR #(.BUFR_DIVIDE("3"), .SIM_DEVICE("7SERIES")) u_bufr (.I(clk_ib), .CE(1'b1), .CLR(bufr_clr), .O(pclk));

    reg [3:0] prst = 4'hF;                                   // pclk-domain reset, async set by the realign
    always @(posedge pclk or posedge bufr_clr) if (bufr_clr) prst <= 4'hF; else prst <= {prst[2:0], 1'b0};
    wire p_rst = prst[3];

    reg tick = 1'b0;                                         // word phase: a word is taken when tick = 1
    always @(posedge pclk) tick <= p_rst ? 1'b0 : ~tick;
    wire ctrl_tick = tick;                                   // (name used by the testbench monitor)
    wire tick_g    = tick;                                   // one word-phase strobe shared by all lanes

    //------------------------------------------------------------------------
    // Configuration into pclk (quasi-static: the host writes WireIn 0x07 before the trigger)
    //------------------------------------------------------------------------
    reg [31:0] cfg_s0 = 32'd0, cfg_s1 = 32'h0055_000A;
    always @(posedge pclk) begin cfg_s0 <= cfg; cfg_s1 <= cfg_s0; end
    wire [4:0]  cfg_tap   = cfg_s1[4:0];
    wire [2:0]  cfg_lane  = cfg_s1[7:5];
    wire        cfg_rev   = cfg_s1[8];
    wire        freeze    = cfg_s1[9];
    wire [11:0] train     = cfg_s1[27:16];
    wire [1:0]  jmode     = cfg_s1[29:28];
    wire        scan_exact = cfg_s1[30];

    reg       tl_t = 1'b0;                                   // tap load: okClk toggle -> pclk edge
    always @(posedge clk) if (tap_load) tl_t <= ~tl_t;
    reg [2:0] tl_s = 3'd0;
    always @(posedge pclk) tl_s <= {tl_s[1:0], tl_t};
    reg [4:0] ld = 5'd0;
    always @(posedge pclk) ld <= (tl_s[2] ^ tl_s[1]) ? (5'd1 << cfg_lane) : 5'd0;

    //------------------------------------------------------------------------
    // Lanes 0..3 = Out1..Out4, 4 = control
    //------------------------------------------------------------------------
    wire [4:0]  pad_p = {lv_ctrl_p, lv_d_p};
    wire [4:0]  pad_n = {lv_ctrl_n, lv_d_n};
    wire [59:0] lw;                                          // each lane's current word
    wire [4:0]  lk;                                          // each lane locked
    wire [19:0] loff;                                        // each lane's alignment offset 0..11
    wire [24:0] ltap;                                        // each lane's IDELAY tap
    wire [39:0] lhits;                                       // each lane's hits out of 255
    wire [4:0]  lev;                                         // each lane evaluated a word this cycle

    wire        c_locked = lk[4];
    wire [3:0]  c_off    = loff[19:16];
    wire        c_dval   = lw[48];                           // control word bit 0 = DVAL
    wire        c_lval   = lw[49];
    wire        c_fval   = lw[50];
    wire        c_fot    = lw[51];
    // Data-lane training check. Measured on the board: shortly before every frame the data lanes carry words
    // that are not the training pattern while the control word still reads idle (not during FOT). With the
    // original rule (four misses unlock a lane) every data lane unlocked there, the frame then only started
    // once the lanes had re-locked on the single training word between bursts: 18 bursts = 36 rows lost.
    // The word boundary of a lane cannot move while its clock runs (it is fixed by the BUFR / ISERDES phase
    // after a reset), so in mode 0 (default) a locked data lane STAYS locked: misses are only counted
    // (diag) and the lane re-aligns on a realign or when the control lane loses lock.
    // jmode: 0 = lock on any DVAL = 0 word, sticky; 1 = the original rule (4 misses unlock);
    //        2 = as 1, judged only outside FOT; 3 = as 1, judged only while the sensor idles.
    wire        c_idle   = ~c_dval & ~c_lval & ~c_fval & ~c_fot;
    wire        c_tp     = (jmode == 2'd2) ? (~c_dval & ~c_fot) :
                           (jmode == 2'd3) ? c_idle : ~c_dval;
    wire        sticky   = (jmode == 2'd0);
    wire [15:0] lmiss_cnt [0:3];
    wire [11:0] lmiss_ctl [0:3];

    function rotmatch(input [11:0] w, input [11:0] p);       // w is some rotation of p
        integer k; reg [23:0] pp;
        begin
            rotmatch = 1'b0; pp = {p, p};
            for (k = 0; k < 12; k = k + 1) if (w == pp[k +: 12]) rotmatch = 1'b1;
        end
    endfunction

    genvar i;
    generate for (i = 0; i < 5; i = i + 1) begin : lane
        wire       d_ib, d_dly;
        wire [4:0] tap_now;
        wire       q1, q2, q3, q4, q5, q6;
        IBUFDS #(.DIFF_TERM(DIFF_TERM), .IOSTANDARD("LVDS_25")) u_ib (.I(pad_p[i]), .IB(pad_n[i]), .O(d_ib));
        (* IODELAY_GROUP = "cmv300_lvds" *)
        IDELAYE2 #(
            .CINVCTRL_SEL("FALSE"), .DELAY_SRC("IDATAIN"), .HIGH_PERFORMANCE_MODE("TRUE"),
            .IDELAY_TYPE("VAR_LOAD"), .IDELAY_VALUE(TAP_INIT), .PIPE_SEL("FALSE"),
            .REFCLK_FREQUENCY(200.0), .SIGNAL_PATTERN("DATA")
        ) u_dly (
            .CNTVALUEOUT(tap_now), .DATAOUT(d_dly), .C(pclk), .CE(1'b0), .CINVCTRL(1'b0),
            .CNTVALUEIN(cfg_tap), .DATAIN(1'b0), .IDATAIN(d_ib), .INC(1'b0), .LD(ld[i]),
            .LDPIPEEN(1'b0), .REGRST(1'b0)
        );
        ISERDESE2 #(
            .DATA_RATE("DDR"), .DATA_WIDTH(6), .DYN_CLKDIV_INV_EN("FALSE"), .DYN_CLK_INV_EN("FALSE"),
            .INIT_Q1(1'b0), .INIT_Q2(1'b0), .INIT_Q3(1'b0), .INIT_Q4(1'b0),
            .INTERFACE_TYPE("NETWORKING"), .IOBDELAY("IFD"), .NUM_CE(1), .OFB_USED("FALSE"),
            .SERDES_MODE("MASTER"), .SRVAL_Q1(1'b0), .SRVAL_Q2(1'b0), .SRVAL_Q3(1'b0), .SRVAL_Q4(1'b0)
        ) u_ser (
            .O(), .Q1(q1), .Q2(q2), .Q3(q3), .Q4(q4), .Q5(q5), .Q6(q6), .Q7(), .Q8(),
            .SHIFTOUT1(), .SHIFTOUT2(), .BITSLIP(1'b0), .CE1(1'b1), .CE2(1'b1), .CLKDIVP(1'b0),
            .CLK(clk_io), .CLKB(~clk_io), .CLKDIV(pclk), .OCLK(1'b0), .DYNCLKDIVSEL(1'b0), .DYNCLKSEL(1'b0),
            .D(1'b0), .DDLY(d_dly), .OFB(1'b0), .OCLKB(1'b0), .RST(p_rst), .SHIFTIN1(1'b0), .SHIFTIN2(1'b0)
        );

        // the 6 bits of this pclk cycle in arrival order, chunk[0] = first received
        wire [5:0] q_new_first = {q6, q5, q4, q3, q2, q1};   // Q1 = first (if the ISERDES orders it so)
        wire [5:0] q_old_first = {q1, q2, q3, q4, q5, q6};   // Q6 = first
        wire [5:0] chunk = (Q_OLDEST_IS_Q6 != 0) ^ cfg_rev ? q_old_first : q_new_first;

        reg [41:0] hist = 42'd0;                             // hist[0] = oldest bit, hist[41] = newest
        always @(posedge pclk) hist <= {chunk, hist[41:6]};

        reg  [3:0]  off  = 4'd0;                             // alignment: window start = base + off
        wire [5:0]  start = (i == 4) ? (6'd12 + off) : (6'd6 + c_off + off);
        wire [41:0] sh   = hist >> start;
        reg  [11:0] word = 12'd0;
        reg         tick = 1'b0;                             // this lane evaluates `word` in this cycle
        reg         ev   = 1'b0;                             // word valid (every word period)
        always @(posedge pclk) begin
            ev <= tick_g;
            if (tick_g) word <= sh[11:0];
        end
        wire [11:0] expect = (i == 4) ? 12'h080 : train;
        wire        exact  = (word == expect);
        wire        fits   = (i == 4) ? ((word & 12'hFC0) == 12'h080) : exact;   // control: 0000_10xx_xxxx
        wire        rot    = rotmatch(word, expect);
        // data lanes only judge words that should carry the training pattern (control: DVAL = 0)
        wire        judge  = (i == 4) ? ev : (ev & c_locked & c_tp);
        always @(*) tick = judge;

        reg         locked = 1'b0;
        reg  [1:0]  miss   = 2'd0;
        reg  [1:0]  hold   = 2'd0;
        reg  [4:0]  good   = 5'd0;
        always @(posedge pclk) begin
            if (p_rst) begin
                locked <= 1'b0; miss <= 2'd0; hold <= 2'd0; good <= 5'd0; off <= 4'd0;
            end else if (freeze) begin
                // alignment held: nothing moves (eye scan)
            end else if (i != 4 && !c_locked) begin
                locked <= 1'b0; good <= 5'd0; miss <= 2'd0;  // a data lane waits for the control lane
            end else if (judge) begin
                if (hold != 2'd0) hold <= hold - 2'd1;
                else if (!locked) begin
                    if (exact) begin
                        good <= good + 5'd1;
                        if (good == LOCK_N - 1) begin locked <= 1'b1; miss <= 2'd0; end
                    end else begin
                        good <= 5'd0; hold <= 2'd2;
                        off  <= (off == 4'd11) ? 4'd0 : off + 4'd1;
                    end
                end else begin
                    if (fits) miss <= 2'd0;
                    else if (miss == 2'd3) begin
                        if (!(sticky && i != 4)) begin locked <= 1'b0; good <= 5'd0; end
                        miss <= 2'd0;
                    end else miss <= miss + 2'd1;
                end
            end
        end
        // diagnostics: training misses of a locked data lane, and the control word at the last one
        reg [15:0] miss_cnt = 16'd0;
        reg [11:0] miss_ctl = 12'd0;
        always @(posedge pclk) begin
            if (p_rst) miss_cnt <= 16'd0;
            else if (!freeze && judge && locked && hold == 2'd0 && !fits) begin
                if (miss_cnt != 16'hFFFF) miss_cnt <= miss_cnt + 16'd1;
                miss_ctl <= lw[59:48];
            end
        end
        if (i < 4) begin : dg
            assign lmiss_cnt[i] = miss_cnt;
            assign lmiss_ctl[i] = miss_ctl;
        end
        wire [2:0] slips  = (off >= 4'd6) ? off - 4'd6 : off; // status names: bit offset inside a chunk ...
        wire       ph_sel = (off >= 4'd6);                    // ... and which chunk starts the word

        // eye-scan counter: out of 255 evaluations, words that are a rotation of the expected word, or (cfg[30],
        // with the alignment frozen) exactly the expected word. The rotation count is blind to a clean bit edge
        // (the word just becomes the neighbouring rotation); the exact count sees it as a step from 255 to 0.
        wire hev = (i == 4) ? ev : (ev & (c_locked ? c_tp : 1'b1));
        wire hit = scan_exact ? ((i == 4) ? (word == 12'h080) : exact) : rot;
        reg [7:0] ev_cnt = 8'd0, hit_cnt = 8'd0, hits = 8'd0;
        always @(posedge pclk) begin
            if (p_rst) begin ev_cnt <= 8'd0; hit_cnt <= 8'd0; end
            else if (hev) begin
                if (ev_cnt == 8'd254) begin hits <= hit_cnt + hit; ev_cnt <= 8'd0; hit_cnt <= 8'd0; end
                else begin ev_cnt <= ev_cnt + 8'd1; hit_cnt <= hit_cnt + hit; end
            end
        end

        assign lw[12*i +: 12]   = word;
        assign lk[i]            = locked;
        assign loff[4*i +: 4]   = off;
        assign ltap[5*i +: 5]   = tap_now;
        assign lhits[8*i +: 8]  = hits;
        assign lev[i]           = ev;
    end endgenerate

    //------------------------------------------------------------------------
    // Output words (one register stage)
    //------------------------------------------------------------------------
    always @(posedge pclk) begin
        wstb      <= lev[4] & ~p_rst;
        words     <= lw[47:0];
        ctrl_word <= lw[59:48];
        aligned   <= &lk & ~p_rst;
    end

    //------------------------------------------------------------------------
    // Status to okClk: a snapshot every 8 pclk cycles, copied on its toggle
    //------------------------------------------------------------------------
    reg [2:0]   snap_div = 3'd0;
    reg         snap_t = 1'b0;
    reg [127:0] snap = 128'd0;
    always @(posedge pclk) begin
        snap_div <= snap_div + 3'd1;
        if (snap_div == 3'd7) begin
            snap   <= {lw[50:48] & {3{c_locked}}, lhits, ltap, loff, lk};   // 3 + 40 + 25 + 20 + 5 = 93 bits
            snap_t <= ~snap_t;
        end
    end
    reg  [2:0]  snap_s = 3'd0;
    reg  [92:0] st_ok = 93'd0;
    reg  [1:0]  rdy_s = 2'd0;
    reg  [12:0] run_win = 13'd0;
    reg         run_seen = 1'b0, running = 1'b0;
    reg         ra_busy = 1'b0;
    reg  [2:0]  ra_snaps = 3'd0;
    always @(posedge clk) begin
        snap_s <= {snap_s[1:0], snap_t};
        rdy_s  <= {rdy_s[0], idc_rdy};
        if (snap_s[2] ^ snap_s[1]) st_ok <= snap[92:0];
        // LVDS clock running: at least one snapshot toggle in each 8192-cycle (81 us) window
        run_win <= run_win + 13'd1;
        if (snap_s[2] ^ snap_s[1]) run_seen <= 1'b1;
        if (run_win == 13'h1FFF) begin running <= run_seen | (snap_s[2] ^ snap_s[1]); run_seen <= 1'b0; end
        // realign in progress: from the trigger until every lane has locked again (fresh snapshots only)
        if (realign) begin ra_busy <= 1'b1; ra_snaps <= 3'd0; end
        else if (ra_busy && ra_cnt == 6'd0 && (snap_s[2] ^ snap_s[1])) begin
            if (ra_snaps != 3'd7) ra_snaps <= ra_snaps + 3'd1;
            if (ra_snaps >= 3'd4 && snap[4:0] == 5'h1F) ra_busy <= 1'b0;
        end
    end

    wire [2:0] sel = (cfg[7:5] > 3'd4) ? 3'd4 : cfg[7:5];
    // diag (quasi-static, read by the host at leisure): crossed from pclk without a handshake; the host reads twice
    reg [15:0] diag_p = 16'd0;
    always @(posedge pclk) diag_p <= cfg_s1[31] ? {4'd0, lmiss_ctl[cfg_lane[1:0]]} : lmiss_cnt[cfg_lane[1:0]];
    always @(posedge clk) diag <= diag_p;
    wire [4:0]  s_lk   = st_ok[4:0];
    wire [19:0] s_off  = st_ok[24:5];
    wire [24:0] s_tap  = st_ok[49:25];
    wire [39:0] s_hits = st_ok[89:50];
    wire [2:0]  s_ctl  = st_ok[92:90];                        // {FVAL, LVAL, DVAL}
    wire [3:0]  so     = s_off[4*sel +: 4];
    wire [3:0]  so_bit = (so >= 4'd6) ? so - 4'd6 : so;
    always @(posedge clk) begin
        status <= {1'b1, ra_busy | (ra_cnt != 6'd0), cfg[9], s_ctl[2], s_ctl[2], s_ctl[1], s_ctl[0],
                   s_tap[5*sel +: 5], (so >= 4'd6), so_bit[2:0], s_hits[8*sel +: 8],
                   cfg[8], running, rdy_s[1], s_lk};
    end
    initial status = 32'h8000_0000;
endmodule
