`timescale 1ns / 1ps
//============================================================================
// CMV300_LvdsCapture.v - LVDS words -> pixel FIFO entries + counters (Final Part 1a)
//
//   Input: one word period at a time from CMV300_Lvds.v (pclk domain, `wstb`
//   once per CLK_IN period): the four data lanes and the control word
//   (§4.1.4: [0] DVAL, [1] LVAL, [2] FVAL).
//
//   Entries: the SAME 48-bit entry as the parallel front end (INTERFACE.md),
//   four 12-bit pixels, the first in [11:0], one entry per valid word:
//       {Out4, Out3, Out2, Out1} = {row 2b+1 px 324+k, row 2b+1 px k, row 2b px 324+k, row 2b px k}
//   (Fig. 19: one burst of 324 words carries two rows; Out1/Out2 the left and
//   right halves of the first row, Out3/Out4 of the second). 324 entries per
//   two rows = 162 per row, exactly as the parallel port; python/cmv300.py
//   puts the pixels back in raster order. pix_eof one pclk cycle after the
//   last word of a frame (FVAL falling), gated like the parallel port: the
//   stream gate opens only between frames, and a frame that loses lane lock
//   half way is not closed (no token: the write DMA drops it).
//
//   Optional frame trailer (WireIn 0x04[6]): one extra entry after the last
//   row, before the token: [15:0] frame sequence number (every frame that
//   entered the pixel FIFO), [47:16] word counter at the frame start (CLK_IN
//   periods, 25 ns at 40 MHz). It lands in the 800 bytes of padding of a
//   488-row frame (bytes 474,336..474,341), so the frame size is unchanged,
//   and in stream mode the host sees every dropped frame as a sequence gap.
//
//   Counters (okClk, updated at every frame end): frames, pixels per row
//   (= 2 x DVAL words per burst), rows (= 2 x bursts), OR / AND of every
//   12-bit pixel, frame period in words, words per 1 ms (= CLK_IN / 1000).
//============================================================================
module CMV300_LvdsCapture #(
    parameter integer MEAS_WINDOW = 100800        // okClk cycles = 1.000 ms
)(
    // word stream (pclk)
    input  wire        pclk,
    input  wire        wstb,
    input  wire [47:0] words,
    input  wire [11:0] ctrl_word,
    input  wire        aligned,
    output reg         pix_valid = 1'b0,
    output reg  [47:0] pix_data = 48'd0,
    output reg         pix_eof = 1'b0,
    output wire        fifo_rst,
    input  wire        acq,                       // okClk level
    input  wire        trailer_en,                // okClk level
    // host (okClk)
    input  wire        clk,
    input  wire        clear,                     // pulse: frame counter to 0
    output reg  [15:0] frame_count = 16'd0,
    output reg  [15:0] last_row_pixels = 16'd0,
    output reg  [15:0] last_frame_rows = 16'd0,
    output reg  [11:0] or_mask = 12'd0,
    output reg  [11:0] and_mask = 12'd0,
    output reg  [23:0] frame_period = 24'd0,
    output reg  [15:0] frames_lost = 16'd0,       // frames abandoned because lane lock was lost mid-frame
    output reg         frame_done_pulse = 1'b0,
    output reg  [15:0] last_seq = 16'd0,          // Part 2a frame marker: trailer sequence number of the frame that just ended
    output reg         last_streamed = 1'b0,      //   and whether it entered the pixel FIFO (only then does it carry that number)
    output reg  [31:0] word_meas = 32'd0
);
    reg [4:0] por = 5'd0;
    always @(posedge pclk) if (!por[4]) por <= por + 5'd1;
    assign fifo_rst = ~por[4];

    wire dval = aligned & ctrl_word[0];
    wire lval = aligned & ctrl_word[1];
    wire fval = aligned & ctrl_word[2];

    reg [1:0]  acq_s = 2'd0, trl_s = 2'd0;
    reg [2:0]  clr_s = 3'd0;
    reg        clr_t = 1'b0;
    reg        fval_d = 1'b0, lval_d = 1'b0;
    reg        in_frame = 1'b0, stream_en = 1'b0, streaming = 1'b0, eof_next = 1'b0;
    reg [15:0] rows = 16'd0, burst_px = 16'd0, last_row_c = 16'd0, last_rows_c = 16'd0, frame_cnt_c = 16'd0, lost_c = 16'd0;
    reg [15:0] seq = 16'd0, seq_l = 16'd0;
    reg        str_l = 1'b0;
    reg [31:0] ts = 32'd0, ts_frame = 32'd0;
    reg [23:0] period_cnt = 24'd0, period_l = 24'd0;
    reg [11:0] or_c = 12'd0, and_c = 12'hFFF, or_l = 12'd0, and_l = 12'd0;
    reg        frame_t = 1'b0, tick_t = 1'b0;
    reg [3:0]  tick_cnt = 4'd0;

    wire [11:0] w_or  = words[11:0] | words[23:12] | words[35:24] | words[47:36];
    wire [11:0] w_and = words[11:0] & words[23:12] & words[35:24] & words[47:36];

    always @(posedge pclk) begin
        pix_valid <= 1'b0;
        pix_eof   <= 1'b0;
        acq_s <= {acq_s[0], acq};
        trl_s <= {trl_s[0], trailer_en};
        clr_s <= {clr_s[1:0], clr_t};
        if (clr_s[2] ^ clr_s[1]) frame_cnt_c <= 16'd0;
        if (eof_next) begin pix_eof <= 1'b1; eof_next <= 1'b0; end

        if (wstb) begin
            ts <= ts + 32'd1;
            tick_cnt <= tick_cnt + 4'd1;
            if (tick_cnt == 4'd15) tick_t <= ~tick_t;
            if (period_cnt != 24'hFFFFFF) period_cnt <= period_cnt + 24'd1;
            fval_d <= fval;
            lval_d <= lval;

            // stream gate: opens only between frames, closes at once
            if (!acq_s[1])                 stream_en <= 1'b0;
            else if (!fval && !in_frame)   stream_en <= 1'b1;

            if (in_frame && !aligned) begin                       // lock lost mid-frame: abandon it (no token)
                in_frame <= 1'b0; streaming <= 1'b0; lost_c <= lost_c + 16'd1;
            end else if (fval && !fval_d) begin                   // frame start (LVAL/DVAL may rise on this word too)
                in_frame  <= 1'b1;
                streaming <= stream_en;
                ts_frame  <= ts;
                period_l  <= period_cnt; period_cnt <= 24'd0;
                rows      <= lval ? 16'd2 : 16'd0;
                burst_px  <= (lval && dval) ? 16'd1 : 16'd0;
                or_c      <= (lval && dval) ? w_or  : 12'd0;
                and_c     <= (lval && dval) ? w_and : 12'hFFF;
                if (lval && dval && stream_en) begin pix_valid <= 1'b1; pix_data <= words; end
            end else if (in_frame) begin
                if (lval && !lval_d) begin rows <= rows + 16'd2; burst_px <= dval ? 16'd1 : 16'd0; end
                else if (lval && dval) burst_px <= burst_px + 16'd1;
                if (!lval && lval_d) last_row_c <= {burst_px[14:0], 1'b0};   // two lanes per row
                if (lval && dval) begin
                    or_c <= or_c | w_or; and_c <= and_c & w_and;
                    if (streaming) begin pix_valid <= 1'b1; pix_data <= words; end
                end
                if (!fval) begin                                  // frame end
                    in_frame <= 1'b0;
                    if (lval_d) last_row_c <= {burst_px[14:0], 1'b0};
                    last_rows_c <= rows; frame_cnt_c <= frame_cnt_c + 16'd1;
                    or_l <= or_c; and_l <= and_c; frame_t <= ~frame_t;
                    seq_l <= seq; str_l <= streaming && stream_en;
                    if (streaming && stream_en) begin
                        if (trl_s[1]) begin pix_valid <= 1'b1; pix_data <= {ts_frame, seq}; end
                        eof_next <= 1'b1;                         // token on the next (non-word) cycle
                        seq <= seq + 16'd1;
                    end
                    streaming <= 1'b0;
                end
            end
        end
    end

    //------------------------------------------------------------------------
    // okClk: counters on the frame-end toggle, words per ms
    //------------------------------------------------------------------------
    reg [2:0]  ft_s = 3'd0, tk_s = 3'd0;
    reg [16:0] win_cnt = 17'd0;
    reg [15:0] edge_cnt = 16'd0;
    always @(posedge clk) begin
        ft_s <= {ft_s[1:0], frame_t};
        tk_s <= {tk_s[1:0], tick_t};
        frame_done_pulse <= ft_s[2] ^ ft_s[1];
        if (ft_s[2] ^ ft_s[1]) begin
            frame_count <= frame_cnt_c; last_row_pixels <= last_row_c; last_frame_rows <= last_rows_c;
            or_mask <= or_l; and_mask <= and_l; frame_period <= period_l; frames_lost <= lost_c;
            last_seq <= seq_l; last_streamed <= str_l;
        end
        if (clear) begin clr_t <= ~clr_t; frame_count <= 16'd0; end
        if (win_cnt == MEAS_WINDOW - 1) begin
            win_cnt <= 17'd0; edge_cnt <= 16'd0;
            word_meas <= {12'd0, edge_cnt, 4'd0};          // x16
        end else begin
            win_cnt <= win_cnt + 17'd1;
            if (tk_s[2] ^ tk_s[1]) edge_cnt <= edge_cnt + 16'd1;
        end
    end
endmodule
