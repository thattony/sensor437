`timescale 1ns / 1ps
//============================================================================
// Sensor_Sequencer.v - Final Project Part 2a: six I2C sensors on one timeline.
//
// One hardware scheduler with a per-sensor period table drives one copy of
// the I2C master (hdl/I2C_Transmit.v) per bus. Every reading, every camera
// frame boundary and every applied motor command becomes a fixed-size
// 16-byte record. Each record carries a timestamp from the same free-running
// okClk counter, so they all share one timeline. The host drains the records
// through PipeOut 0xA2.
//
// PERIODS. The six periods (240, 80, 13.33, 20, 4.545, 2.5 ms) have no common
// tick, so each sensor has its own down-counter of okClk cycles
// (100.8 MHz, 9.92 ns). It reloads with its own period and raises a request.
// The defaults are exact cycle counts (220 Hz = 458,182 cycles, 0.00004 %
// off). A WireIn override (0.1 ms units) replaces one, e.g. 100 = 10.0 ms =
// 100 Hz on the temperature sensor. A request that is still waiting when the
// next one comes is a missed poll: it is counted and flagged (LATE) in that
// sensor's next record.
//
// BUSES. Each bus engine serves its own three sensors, fastest first.
// For each one it runs a register read with auto-increment: START, SAD+W,
// register, Sr, SAD+R, n bytes, STOP. At TICK_DIVIDE = 63 the master runs
// SCL at 100.8 MHz / (63 x 4) = 400 kHz. The host configures the sensors
// (ODR, BDU, continuous mode) through u_i2c at 100 kHz first, then hands the
// buses over (WireIn 0x08 bits 1/2).
//
//   id  sensor               bus addr reg   bytes  default period      payload bytes 0..n-1
//   0   ADT7420 temperature  0   0x48 0x00  2      240 ms   (4.167 Hz) T MSB, T LSB
//   1   HTS221 humidity      0   0x5F 0xA8  4      80 ms    (12.5 Hz)  H_OUT L,H, T_OUT L,H (bit 7 = auto-increment)
//   2   LPS35HW pressure     0   0x5C 0x28  5      13.33 ms (75 Hz)    P XL,L,H, T L,H (IF_ADD_INC default on)
//   3   AD7156 capacitance   1   0x48 0x00  5      20 ms    (50 Hz)    status, CH1 H,L, CH2 H,L
//   4   LSM303 magnetometer  1   0x1E 0x03  6      4.545 ms (220 Hz)   X H,L, Z H,L, Y H,L
//   5   LSM303 accelerometer 1   0x19 0xA8  6      2.5 ms   (400 Hz)   X L,H, Y L,H, Z L,H (bit 7 = auto-increment)
//   6   frame marker         -   -    -     8      every frame end     frames seen [15:0], stream seq [15:0], rows [15:0], flags, 0
//   7   motor command        -   -    -     8      every command applied duty [11:0] L,H, flags (EN, DIR, burst, watchdog, ...), tag L,H, 0,0,0
//
// RECORD (four 32-bit words, little-endian on the pipe = 16 bytes):
//   word 0  [31:24] id, [23] LATE (a poll was missed since the last record of this id), [22] FSM error,
//           [21] NACK (any frame not acknowledged), [20] dropped records before this one,
//           [19:16] payload length in bytes, [15:0] sequence number per id
//   word 1  timestamp: okClk cycles (32 bits, 9.92 ns, wraps every 42.6 s - the host unwraps it)
//           sensors: the START of the I2C transaction; frame marker: frame end (last row seen in okClk);
//           motor: the clock edge where the new EN/DIR/PWM reached the output flops
//   word 2  payload bytes 0..3 (byte 0 in [7:0])
//   word 3  payload bytes 4..7
//
// HOST CONTRACT
//   WireIn  0x08 [0] sensor polling on, [1] own bus 0, [2] own bus 1, [3] frame markers on, [4] motor records on,
//                [5] clear (level: empties the FIFO, zeroes sequence numbers and counters)
//   WireIn  0x09 [15:0] period of id 0, [31:16] id 1   (0.1 ms units, 0 = default above)
//   WireIn  0x0A [15:0] id 2, [31:16] id 3
//   WireIn  0x0B [15:0] id 4, [31:16] id 5
//   WireOut 0x30 [31] present, [30:24] missed polls (all sensors, 7 bits, saturates), [23:16] dropped records
//                (FIFO full, saturates), [15] overflow sticky, [12:0] FIFO fill in 32-bit words
//   PipeOut 0xA2 the records: read 16 x (fill / 4) bytes - never more than the FIFO holds
//============================================================================
module Sensor_Sequencer #(
    parameter integer TICK_DIVIDE = 63          // 400 kHz SCL (I2C_Transmit: four states per bit)
)(
    input  wire        clk,                     // okClk, 100.8 MHz
    input  wire        rst,
    input  wire [31:0] ts,                      // the common timestamp counter (top level)
    input  wire [31:0] cfg,                     // WireIn 0x08
    input  wire [31:0] per01, per23, per45,     // WireIn 0x09..0x0B
    // camera frame boundary (okClk pulse) and what to put in the marker
    input  wire        frame_evt,
    input  wire [15:0] frame_count,
    input  wire [15:0] frame_seq,
    input  wire [15:0] frame_rows,
    input  wire        frame_streamed,
    // motor command applied (okClk pulse) and its payload
    input  wire        motor_evt,
    input  wire [63:0] motor_payload,
    // the two buses (open drain: 1 = pull low)
    output wire        scl0_low, sda0_low,
    input  wire        scl0_in, sda0_in,
    output wire        scl1_low, sda1_low,
    input  wire        scl1_in, sda1_in,
    // PipeOut 0xA2 (word valid the clock after po_read) and WireOut 0x30
    input  wire        po_read,
    output wire [31:0] po_data,
    output wire [31:0] status
);
    wire clear   = rst | cfg[5];
    wire poll_on = cfg[0];

    //------------------------------------------------------------------------
    // Period table and timers
    //------------------------------------------------------------------------
    localparam [31:0] P0 = 32'd24_192_000;   // 240 ms
    localparam [31:0] P1 = 32'd8_064_000;    // 80 ms
    localparam [31:0] P2 = 32'd1_344_000;    // 13.333 ms
    localparam [31:0] P3 = 32'd2_016_000;    // 20 ms
    localparam [31:0] P4 = 32'd458_182;      // 4.5455 ms
    localparam [31:0] P5 = 32'd252_000;      // 2.5 ms

    wire [15:0] ov [0:5];
    assign ov[0] = per01[15:0]; assign ov[1] = per01[31:16];
    assign ov[2] = per23[15:0]; assign ov[3] = per23[31:16];
    assign ov[4] = per45[15:0]; assign ov[5] = per45[31:16];
    wire [31:0] pdef [0:5];
    assign pdef[0] = P0; assign pdef[1] = P1; assign pdef[2] = P2;
    assign pdef[3] = P3; assign pdef[4] = P4; assign pdef[5] = P5;

    reg  [31:0] period [0:5];                  // registered: keeps the multiplier off the timer path
    reg  [31:0] tmr    [0:5];
    reg  [5:0]  req  = 6'd0;                   // waiting to be served
    reg  [5:0]  late = 6'd0;                   // a poll was missed since the last record of this id
    wire [5:0]  serve;                         // from the bus engines: request taken (clears req and late)
    reg  [6:0]  missed = 7'd0;
    reg         poll_d = 1'b0;

    integer i;
    initial for (i = 0; i < 6; i = i + 1) begin period[i] = 32'd0; tmr[i] = 32'd0; end

    always @(posedge clk) begin
        poll_d <= poll_on;
        for (i = 0; i < 6; i = i + 1)
            period[i] <= (ov[i] == 16'd0) ? pdef[i] : ov[i] * 32'd10080;
        if (clear || !poll_on) begin
            req <= 6'd0; late <= 6'd0;
            if (clear) missed <= 7'd0;
            for (i = 0; i < 6; i = i + 1) tmr[i] <= 32'd0;   // first poll of every sensor at the enable edge
        end else begin
            for (i = 0; i < 6; i = i + 1) begin
                if (tmr[i] == 32'd0) begin
                    tmr[i] <= period[i] - 32'd1;
                    req[i] <= 1'b1;
                    if (req[i] && !serve[i]) begin
                        late[i] <= 1'b1;
                        if (missed != 7'h7F) missed <= missed + 7'd1;
                    end else if (serve[i]) late[i] <= 1'b0;
                end else begin
                    // a period shortened by an override takes effect at once (else a 240 ms countdown runs out first)
                    tmr[i] <= (tmr[i] >= period[i]) ? period[i] - 32'd1 : tmr[i] - 32'd1;
                    if (serve[i]) begin req[i] <= 1'b0; late[i] <= 1'b0; end
                end
            end
        end
    end

    //------------------------------------------------------------------------
    // Two bus engines
    //------------------------------------------------------------------------
    wire        b_valid [0:1];
    wire [127:0] b_rec  [0:1];
    wire        b_take  [0:1];
    wire [2:0]  b_serve0, b_serve1;            // local: sensors {2,1,0} / {5,4,3}
    assign serve = {b_serve1, b_serve0};

    Seq_Bus #(.TICK_DIVIDE(TICK_DIVIDE),
              .ID0(8'd0), .ADDR0(8'h90), .REG0(8'h00), .N0(4'd2),     // ADT7420
              .ID1(8'd1), .ADDR1(8'hBE), .REG1(8'hA8), .N1(4'd4),     // HTS221
              .ID2(8'd2), .ADDR2(8'hB8), .REG2(8'h28), .N2(4'd5))     // LPS35HW
    u_bus0 (
        .clk(clk), .clear(clear), .run(poll_on & cfg[1]), .ts(ts),
        .req(req[2:0]), .late(late[2:0]), .serve(b_serve0),
        .scl_low(scl0_low), .sda_low(sda0_low), .scl_in(scl0_in), .sda_in(sda0_in),
        .rec_valid(b_valid[0]), .rec(b_rec[0]), .rec_take(b_take[0])
    );
    Seq_Bus #(.TICK_DIVIDE(TICK_DIVIDE),
              .ID0(8'd3), .ADDR0(8'h90), .REG0(8'h00), .N0(4'd5),     // AD7156
              .ID1(8'd4), .ADDR1(8'h3C), .REG1(8'h03), .N1(4'd6),     // LSM303 magnetometer
              .ID2(8'd5), .ADDR2(8'h32), .REG2(8'hA8), .N2(4'd6))     // LSM303 accelerometer
    u_bus1 (
        .clk(clk), .clear(clear), .run(poll_on & cfg[2]), .ts(ts),
        .req(req[5:3]), .late(late[5:3]), .serve(b_serve1),
        .scl_low(scl1_low), .sda_low(sda1_low), .scl_in(scl1_in), .sda_in(sda1_in),
        .rec_valid(b_valid[1]), .rec(b_rec[1]), .rec_take(b_take[1])
    );

    //------------------------------------------------------------------------
    // Frame markers and motor records: one holding register each
    //------------------------------------------------------------------------
    reg         f_valid = 1'b0, m_valid = 1'b0;
    reg [127:0] f_rec = 128'd0, m_rec = 128'd0;
    reg [15:0]  f_seq = 16'd0, m_seq = 16'd0;
    reg         f_drop = 1'b0, m_drop = 1'b0;   // an event found its register still full
    wire        f_take, m_take;
    always @(posedge clk) begin
        if (clear) begin
            f_valid <= 1'b0; m_valid <= 1'b0; f_seq <= 16'd0; m_seq <= 16'd0; f_drop <= 1'b0; m_drop <= 1'b0;
        end else begin
            if (f_take) f_valid <= 1'b0;
            if (frame_evt && cfg[3]) begin
                if (f_valid && !f_take) f_drop <= 1'b1;
                else begin
                    f_valid <= 1'b1; f_seq <= f_seq + 16'd1;
                    f_rec <= {8'd0, 7'd0, frame_streamed, frame_rows, frame_seq, frame_count,
                              ts, 8'd6, 3'b000, f_drop, 4'd8, f_seq};
                    f_drop <= 1'b0;
                end
            end
            if (m_take) m_valid <= 1'b0;
            if (motor_evt && cfg[4]) begin
                if (m_valid && !m_take) m_drop <= 1'b1;
                else begin
                    m_valid <= 1'b1; m_seq <= m_seq + 16'd1;
                    m_rec <= {motor_payload, ts, 8'd7, 3'b000, m_drop, 4'd8, m_seq};
                    m_drop <= 1'b0;
                end
            end
        end
    end

    //------------------------------------------------------------------------
    // Record writer: one source at a time, four words, only if four fit
    //------------------------------------------------------------------------
    wire        fifo_full, fifo_wr_busy, fifo_rd_busy, fifo_ovf;
    wire [12:0] fifo_count;                     // words, 0..4096
    reg         wr_en = 1'b0;
    reg  [31:0] wr_din = 32'd0;
    reg  [127:0] cur = 128'd0;
    reg  [1:0]  wcnt = 2'd0;
    reg         writing = 1'b0;
    reg  [7:0]  dropped = 8'd0;
    reg         ovf_sticky = 1'b0;
    reg  [1:0]  rr = 2'd0;                      // round-robin start point
    reg  [3:0]  grant;

    wire [3:0] valids = {m_valid, f_valid, b_valid[1], b_valid[0]};
    always @(*) begin
        grant = 4'd0;
        case (rr)
            2'd0: grant = valids[0] ? 4'b0001 : valids[1] ? 4'b0010 : valids[2] ? 4'b0100 : valids[3] ? 4'b1000 : 4'd0;
            2'd1: grant = valids[1] ? 4'b0010 : valids[2] ? 4'b0100 : valids[3] ? 4'b1000 : valids[0] ? 4'b0001 : 4'd0;
            2'd2: grant = valids[2] ? 4'b0100 : valids[3] ? 4'b1000 : valids[0] ? 4'b0001 : valids[1] ? 4'b0010 : 4'd0;
            default: grant = valids[3] ? 4'b1000 : valids[0] ? 4'b0001 : valids[1] ? 4'b0010 : valids[2] ? 4'b0100 : 4'd0;
        endcase
    end
    wire take_now = !writing && !clear && (grant != 4'd0);
    assign b_take[0] = take_now & grant[0];
    assign b_take[1] = take_now & grant[1];
    assign f_take    = take_now & grant[2];
    assign m_take    = take_now & grant[3];
    wire [127:0] sel_rec = grant[0] ? b_rec[0] : grant[1] ? b_rec[1] : grant[2] ? f_rec : m_rec;
    reg  drop_flag = 1'b0;                      // marks the next written record after a FIFO-full drop
    wire room = !fifo_wr_busy && (fifo_count <= 13'd4092);

    always @(posedge clk) begin
        wr_en <= 1'b0;
        if (clear) begin
            writing <= 1'b0; wcnt <= 2'd0; dropped <= 8'd0; ovf_sticky <= 1'b0; drop_flag <= 1'b0;
        end else begin
            if (fifo_ovf) ovf_sticky <= 1'b1;
            if (take_now) begin
                rr <= rr + 2'd1;
                if (room) begin
                    cur     <= {sel_rec[127:21], sel_rec[20] | drop_flag, sel_rec[19:0]};
                    writing <= 1'b1; wcnt <= 2'd0; drop_flag <= 1'b0;
                end else begin
                    drop_flag <= 1'b1;
                    if (dropped != 8'hFF) dropped <= dropped + 8'd1;
                end
            end else if (writing) begin
                wr_en  <= 1'b1;
                wr_din <= cur[32 * wcnt +: 32];
                wcnt   <= wcnt + 2'd1;
                if (wcnt == 2'd3) writing <= 1'b0;
            end
        end
    end

    // std read mode, latency 1: po_read pops, the word is on dout the next clock (what the PipeOut expects)
    xpm_fifo_sync #(
        .DOUT_RESET_VALUE("0"), .ECC_MODE("no_ecc"), .FIFO_MEMORY_TYPE("block"), .FIFO_READ_LATENCY(1),
        .FIFO_WRITE_DEPTH(4096), .FULL_RESET_VALUE(0), .PROG_EMPTY_THRESH(10), .PROG_FULL_THRESH(4000),
        .RD_DATA_COUNT_WIDTH(13), .READ_DATA_WIDTH(32), .READ_MODE("std"), .SIM_ASSERT_CHK(0),
        .USE_ADV_FEATURES("0707"), .WAKEUP_TIME(0), .WRITE_DATA_WIDTH(32), .WR_DATA_COUNT_WIDTH(13)
    ) u_fifo (
        .sleep(1'b0), .rst(clear), .wr_clk(clk), .wr_en(wr_en & ~fifo_wr_busy), .din(wr_din),
        .full(fifo_full), .prog_full(), .wr_data_count(fifo_count), .overflow(fifo_ovf), .wr_rst_busy(fifo_wr_busy),
        .almost_full(), .wr_ack(), .rd_en(po_read & ~fifo_rd_busy), .dout(po_data), .empty(), .prog_empty(),
        .rd_data_count(), .underflow(), .rd_rst_busy(fifo_rd_busy), .almost_empty(), .data_valid(),
        .injectsbiterr(1'b0), .injectdbiterr(1'b0), .sbiterr(), .dbiterr()
    );

    assign status = {1'b1, missed, dropped, ovf_sticky, 2'b00, fifo_count};
endmodule


//============================================================================
// Seq_Bus - one bus: three sensors, one I2C master, fixed priority 2 > 1 > 0
// (fastest first). Produces one record per transaction.
//============================================================================
module Seq_Bus #(
    parameter integer TICK_DIVIDE = 63,
    parameter [7:0] ID0 = 8'd0, ADDR0 = 8'h00, REG0 = 8'h00, parameter [3:0] N0 = 4'd1,
    parameter [7:0] ID1 = 8'd1, ADDR1 = 8'h00, REG1 = 8'h00, parameter [3:0] N1 = 4'd1,
    parameter [7:0] ID2 = 8'd2, ADDR2 = 8'h00, REG2 = 8'h00, parameter [3:0] N2 = 4'd1
)(
    input  wire        clk,
    input  wire        clear,
    input  wire        run,
    input  wire [31:0] ts,
    input  wire [2:0]  req,
    input  wire [2:0]  late,
    output reg  [2:0]  serve = 3'd0,           // one-clock pulse: request taken
    output wire        scl_low, sda_low,
    input  wire        scl_in, sda_in,
    output reg         rec_valid = 1'b0,
    output reg  [127:0] rec = 128'd0,
    input  wire        rec_take
);
    localparam S_IDLE = 2'd0, S_WAIT_BUSY = 2'd1, S_WAIT_DONE = 2'd2, S_REC = 2'd3;
    reg [1:0]  st = S_IDLE;
    reg        start = 1'b0;
    reg [7:0]  addr = 8'd0, regp = 8'd0, id = 8'd0;
    reg [3:0]  nb = 4'd1;
    reg        lt = 1'b0;
    reg [31:0] t0 = 32'd0;
    reg [15:0] seq0 = 16'd0, seq1 = 16'd0, seq2 = 16'd0;
    reg [1:0]  who = 2'd0;

    wire [3:0]  acks;
    wire [63:0] rx;
    wire        busy, done, ferr;
    wire [7:0]  fsm;

    I2C_Transmit #(.TICK_DIVIDE(TICK_DIVIDE)) u_i2c (
        .clk(clk), .rst(clear), .start(start), .tx_byte(addr),
        .param2({15'd0, 1'b0, 8'd0, regp}), .param3({24'd0, 4'd0, nb}),
        .scl_low(scl_low), .sda_low(sda_low), .scl_in(scl_in), .sda_in(sda_in),
        .ACK_frames(acks), .rx_data(rx), .busy(busy), .done(done), .error_bit(ferr), .State(fsm)
    );

    // payload byte k in rec[64 + 8k +: 8]: the I2C master puts the first byte in rx[63:56]
    wire [63:0] payload = {rx[7:0], rx[15:8], rx[23:16], rx[31:24], rx[39:32], rx[47:40], rx[55:48], rx[63:56]};
    wire [15:0] seq_now = (who == 2'd2) ? seq2 : (who == 2'd1) ? seq1 : seq0;

    always @(posedge clk) begin
        start <= 1'b0;
        serve <= 3'd0;
        if (rec_take) rec_valid <= 1'b0;
        if (clear) begin
            st <= S_IDLE; rec_valid <= 1'b0; seq0 <= 16'd0; seq1 <= 16'd0; seq2 <= 16'd0;
        end else case (st)
            S_IDLE: if (run && !rec_valid) begin
                if (req[2]) begin
                    who <= 2'd2; id <= ID2; addr <= ADDR2; regp <= REG2; nb <= N2; lt <= late[2];
                    serve <= 3'b100; start <= 1'b1; t0 <= ts; st <= S_WAIT_BUSY;
                end else if (req[1]) begin
                    who <= 2'd1; id <= ID1; addr <= ADDR1; regp <= REG1; nb <= N1; lt <= late[1];
                    serve <= 3'b010; start <= 1'b1; t0 <= ts; st <= S_WAIT_BUSY;
                end else if (req[0]) begin
                    who <= 2'd0; id <= ID0; addr <= ADDR0; regp <= REG0; nb <= N0; lt <= late[0];
                    serve <= 3'b001; start <= 1'b1; t0 <= ts; st <= S_WAIT_BUSY;
                end
            end
            S_WAIT_BUSY: if (busy) st <= S_WAIT_DONE;          // the master took the start
            S_WAIT_DONE: if (!busy) st <= S_REC;              // the master ends every transaction with a STOP (a NACK aborts to it)
            S_REC: begin
                rec <= {payload, t0, id, lt, ferr, |acks, 1'b0, nb, seq_now};
                rec_valid <= 1'b1;
                case (who) 2'd2: seq2 <= seq2 + 16'd1; 2'd1: seq1 <= seq1 + 16'd1; default: seq0 <= seq0 + 16'd1; endcase
                st <= S_IDLE;
            end
        endcase
    end
endmodule
