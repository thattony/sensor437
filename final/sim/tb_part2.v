`timescale 1ns / 1ps
//============================================================================
// tb_part2.v - Final Project Part 2: Sensor_Sequencer + Motor_PWM.
//
// Six behavioural I2C slaves (sim/i2c_slave_model.v) on two pulled-up buses,
// a fake camera that ends a frame every 2.405 ms, and a "host" that drains
// PipeOut 0xA2 every millisecond the way python/final_part2.py does: it reads
// WireOut 0x30 first, then exactly that many whole records.
//
// Checks: every record well-formed; per-sensor sequence numbers without gaps;
// the six rates (from timestamps) against the period table; payload bytes
// equal to the slave registers; no NACK, LATE or drop; frame markers once per
// frame with the right counters; a 100 Hz override on the temperature sensor;
// motor: EN duty, dead time around a reversal, a hardware-timed burst, the
// watchdog, disarm, and a record for each.
//   ./build.sh --sim-part2   ->  RESULT: ALL PASS
//============================================================================
module tb_part2;
    reg clk = 1'b0;
    always #4.96 clk = ~clk;                    // 100.8 MHz okClk
    localparam real TCK = 9.92;

    reg  [31:0] ts = 32'd0;
    always @(posedge clk) ts <= ts + 32'd1;

    reg         rst = 1'b1;
    reg  [31:0] cfg = 32'd0, per01 = 32'd0, per23 = 32'd0, per45 = 32'd0;
    reg         frame_evt = 1'b0;
    reg  [15:0] frame_count = 16'd0, frame_seq = 16'd0;
    reg  [31:0] mcmd = 32'd0, mcfg = 32'd0, mper = 32'd0;

    // buses: open drain + pull-ups
    wire scl0, sda0, scl1, sda1;
    pullup (scl0); pullup (sda0); pullup (scl1); pullup (sda1);
    wire scl0_low, sda0_low, scl1_low, sda1_low;
    assign scl0 = scl0_low ? 1'b0 : 1'bz;  assign sda0 = sda0_low ? 1'b0 : 1'bz;
    assign scl1 = scl1_low ? 1'b0 : 1'bz;  assign sda1 = sda1_low ? 1'b0 : 1'bz;

    i2c_slave_model #(.ADDR(7'h48), .NAME("ADT7420"), .VERBOSE(0)) s_adt (.scl(scl0), .sda(sda0));
    i2c_slave_model #(.ADDR(7'h5F), .NAME("HTS221"),  .VERBOSE(0)) s_hts (.scl(scl0), .sda(sda0));
    i2c_slave_model #(.ADDR(7'h5C), .NAME("LPS35HW"), .VERBOSE(0)) s_lps (.scl(scl0), .sda(sda0));
    i2c_slave_model #(.ADDR(7'h48), .NAME("AD7156"),  .VERBOSE(0)) s_cap (.scl(scl1), .sda(sda1));
    i2c_slave_model #(.ADDR(7'h1E), .NAME("LSM303M"), .VERBOSE(0)) s_mag (.scl(scl1), .sda(sda1));
    i2c_slave_model #(.ADDR(7'h19), .NAME("LSM303A"), .VERBOSE(0)) s_acc (.scl(scl1), .sda(sda1));

    wire        mot_evt, en_pin, dir_pin, chan2;
    wire [63:0] mot_payload;
    wire [31:0] mot_status;
    Motor_PWM #(.DEAD(10_080)) u_mot (                  // 100 us dead time in simulation
        .clk(clk), .rst(rst), .cmd(mcmd), .cfg(mcfg), .per(mper),
        .en_pin(en_pin), .dir_pin(dir_pin), .chan2(chan2), .evt(mot_evt), .evt_payload(mot_payload), .status(mot_status)
    );

    reg         po_read = 1'b0;
    wire [31:0] po_data, status;
    Sensor_Sequencer #(.TICK_DIVIDE(63)) dut (
        .clk(clk), .rst(rst), .ts(ts), .cfg(cfg), .per01(per01), .per23(per23), .per45(per45),
        .frame_evt(frame_evt), .frame_count(frame_count), .frame_seq(frame_seq), .frame_rows(16'd488), .frame_streamed(1'b1),
        .motor_evt(mot_evt), .motor_payload(mot_payload),
        .scl0_low(scl0_low), .sda0_low(sda0_low), .scl0_in(scl0), .sda0_in(sda0),
        .scl1_low(scl1_low), .sda1_low(sda1_low), .scl1_in(scl1), .sda1_in(sda1),
        .po_read(po_read), .po_data(po_data), .status(status)
    );

    //------------------------------------------------------------------------
    // checks
    //------------------------------------------------------------------------
    integer fails = 0;
    task check(input cond, input [8*96-1:0] what);
        begin
            if (cond) $display("TB: PASS %0s", what);
            else begin $display("TB: FAIL %0s", what); fails = fails + 1; end
        end
    endtask

    // expected payloads (bytes 0..7, byte 0 in [7:0])
    reg [63:0] exp_pl [0:5];
    reg [3:0]  exp_len [0:5];
    initial begin
        s_adt.mem[8'h00] = 8'h0C; s_adt.mem[8'h01] = 8'h88;
        s_hts.mem[8'hA8] = 8'h11; s_hts.mem[8'hA9] = 8'h22; s_hts.mem[8'hAA] = 8'h33; s_hts.mem[8'hAB] = 8'h44;
        s_lps.mem[8'h28] = 8'h01; s_lps.mem[8'h29] = 8'h02; s_lps.mem[8'h2A] = 8'h3F; s_lps.mem[8'h2B] = 8'hD0; s_lps.mem[8'h2C] = 8'h07;
        s_cap.mem[8'h00] = 8'h03; s_cap.mem[8'h01] = 8'h81; s_cap.mem[8'h02] = 8'h20; s_cap.mem[8'h03] = 8'h7F; s_cap.mem[8'h04] = 8'hF0;
        s_mag.mem[8'h03] = 8'h01; s_mag.mem[8'h04] = 8'h23; s_mag.mem[8'h05] = 8'hFE; s_mag.mem[8'h06] = 8'h45; s_mag.mem[8'h07] = 8'h00; s_mag.mem[8'h08] = 8'h67;
        s_acc.mem[8'hA8] = 8'h10; s_acc.mem[8'hA9] = 8'h00; s_acc.mem[8'hAA] = 8'hF0; s_acc.mem[8'hAB] = 8'hFF; s_acc.mem[8'hAC] = 8'h00; s_acc.mem[8'hAD] = 8'h40;
        exp_pl[0] = 64'h0000_0000_0000_880C;          exp_len[0] = 2;
        exp_pl[1] = 64'h0000_0000_4433_2211;          exp_len[1] = 4;
        exp_pl[2] = 64'h0000_0007_D03F_0201;          exp_len[2] = 5;
        exp_pl[3] = 64'h0000_00F0_7F20_8103;          exp_len[3] = 5;
        exp_pl[4] = 64'h0000_6700_45FE_2301;          exp_len[4] = 6;
        exp_pl[5] = 64'h0000_4000_FFF0_0010;          exp_len[5] = 6;
    end

    // record bookkeeping
    integer n_rec [0:7];
    integer last_seq [0:7];
    reg [31:0] first_ts [0:7], last_ts [0:7];   // first_ts = SECOND record: all six fire together at the enable edge
    integer bad_seq = 0, bad_payload = 0, bad_flags = 0, bad_len = 0, bad_frame = 0, bad_id = 0;
    integer mot_n = 0;
    reg [63:0] mot_pl [0:31];
    reg [31:0] mot_ts [0:31];
    integer k;
    task reset_book;
        begin
            for (k = 0; k < 8; k = k + 1) begin n_rec[k] = 0; last_seq[k] = -1; end
            bad_seq = 0; bad_payload = 0; bad_flags = 0; bad_len = 0; bad_frame = 0; bad_id = 0;
        end
    endtask

    task take_record(input [127:0] r);
        reg [7:0] id; reg [15:0] sq; reg [3:0] ln; reg [3:0] fl; reg [31:0] t; reg [63:0] pl;
        begin
            id = r[31:24]; fl = r[23:20]; ln = r[19:16]; sq = r[15:0]; t = r[63:32]; pl = r[127:64];
            if (id > 7) bad_id = bad_id + 1;
            else begin
                if (last_seq[id] >= 0 && sq != ((last_seq[id] + 1) & 16'hFFFF)) bad_seq = bad_seq + 1;
                last_seq[id] = sq;
                if (n_rec[id] == 1) first_ts[id] = t;
                last_ts[id] = t;
                n_rec[id] = n_rec[id] + 1;
                if (fl != 4'd0) begin
                    bad_flags = bad_flags + 1;
                    $display("TB: record id %0d seq %0d flags %b", id, sq, fl);
                end
                if (id < 6) begin
                    if (ln != exp_len[id]) bad_len = bad_len + 1;
                    if (pl != exp_pl[id]) begin
                        bad_payload = bad_payload + 1;
                        if (bad_payload < 4) $display("TB: id %0d payload %h, want %h", id, pl, exp_pl[id]);
                    end
                end else if (id == 6) begin
                    // marker k carries frame count k+1 (the fake camera counts before the pulse), seq k, 488 rows, streamed
                    if (pl[15:0] != sq + 16'd1 || pl[31:16] != sq || pl[47:32] != 16'd488 || pl[48] != 1'b1) bad_frame = bad_frame + 1;
                end else if (id == 7) begin
                    if (mot_n < 32) begin mot_pl[mot_n] = pl; mot_ts[mot_n] = t; end
                    mot_n = mot_n + 1;
                end
            end
        end
    endtask

    // the host: every 1 ms read the fill level, then that many whole records
    reg  host_on = 1'b0;
    reg  [127:0] acc = 128'd0;
    integer w, nw, widx;
    always begin
        #(1_000_000.0);
        if (host_on) begin
            @(posedge clk);
            nw = (status[12:0] / 4) * 4;
            widx = 0;
            for (w = 0; w < nw + 1; w = w + 1) begin
                po_read <= (w < nw);
                @(posedge clk);
                if (w >= 1) begin                    // data of the read issued one clock earlier
                    acc[32 * ((w - 1) % 4) +: 32] = po_data;
                    if ((w - 1) % 4 == 3) take_record(acc);
                end
            end
            po_read <= 1'b0;
        end
    end

    // fake camera: a frame end every 2.405 ms while frames_on
    reg frames_on = 1'b0;
    always begin
        #(2_405_000.0);
        if (frames_on) begin
            @(posedge clk);
            frame_count <= frame_count + 16'd1;          // new value at the pulse, as in CMV300_LvdsCapture.v
            frame_seq   <= frame_count;
            frame_evt   <= 1'b1;
            @(posedge clk);
            frame_evt   <= 1'b0;
        end
    end

    // EN duty measurement
    integer en_hi = 0, en_tot = 0;
    reg     meas = 1'b0;
    always @(posedge clk) if (meas) begin en_tot = en_tot + 1; if (en_pin) en_hi = en_hi + 1; end
    // DIR must never change while EN is high, and EN must stay low for the whole dead time
    reg dir_d = 1'b0, en_d = 1'b0;
    integer dir_while_en = 0;
    always @(posedge clk) begin
        dir_d <= dir_pin; en_d <= en_pin;
        if (dir_pin != dir_d && (en_pin || en_d)) dir_while_en = dir_while_en + 1;
    end

    real rate, expect_rate;
    integer id;
    reg [31:0] tcmd;
    integer m0;
    reg [8*96-1:0] msg;
    task send_cmd(input [11:0] duty, input dir, input en, input burst, input [15:0] tag);
        begin
            @(posedge clk);
            mcmd <= {tag, ~mcmd[15], burst, en, dir, duty};
        end
    endtask

    initial begin
        reset_book;
        repeat (20) @(posedge clk);
        rst <= 1'b0;
        cfg <= 32'h20;                                 // clear
        repeat (50) @(posedge clk);
        cfg <= 32'h00;
        repeat (50) @(posedge clk);

        //--------------------------------------------------------------------
        // 1. all six sensors + frame markers for 200 ms
        //--------------------------------------------------------------------
        host_on <= 1'b1; frames_on <= 1'b1;
        cfg <= 32'h0F;                                 // poll, own both buses, frame markers
        #(200_000_000.0);
        cfg <= 32'h08;                                 // stop polling (markers go on)
        frames_on <= 1'b0;
        #(3_000_000.0);                                // let the host drain
        check(bad_id == 0 && bad_len == 0, "every record has a known id and the right payload length");
        check(bad_seq == 0, "sequence numbers per id without gaps");
        check(bad_flags == 0, "no NACK, FSM error, LATE or drop flag on any record");
        check(bad_payload == 0, "every payload equals the slave's registers in order (8-byte reads, auto-increment)");
        for (id = 0; id < 6; id = id + 1) begin
            expect_rate = (id == 0) ? 1000.0 / 240 : (id == 1) ? 12.5 : (id == 2) ? 75.0 : (id == 3) ? 50.0 : (id == 4) ? 220.0 : 400.0;
            if (n_rec[id] > 3) begin
                rate = (n_rec[id] - 2) / ((last_ts[id] - first_ts[id]) * TCK * 1e-9);
                $display("TB: id %0d: %0d records, %.3f Hz from the timestamps (target %.3f Hz, %.3f %%)",
                         id, n_rec[id], rate, expect_rate, 100.0 * (rate - expect_rate) / expect_rate);
                $sformat(msg, "id %0d rate within 0.5 %% of its period table entry", id);
                check(rate > expect_rate * 0.995 && rate < expect_rate * 1.005, msg);
            end else begin
                $display("TB: id %0d: %0d records (too few in 200 ms for a rate)", id, n_rec[id]);
                $sformat(msg, "id %0d polled at the enable edge", id);
                check(n_rec[id] >= 1, msg);
            end
        end
        check(n_rec[6] >= 82 && n_rec[6] <= 85, "one frame marker per frame (2.405 ms frames for ~203 ms)");
        check(bad_frame == 0, "frame markers carry frames seen, trailer seq, rows, streamed");
        check(status[23:16] == 8'd0 && status[15] == 1'b0, "no dropped records, no FIFO overflow");
        check(status[30:24] == 7'd0, "no missed polls");

        //--------------------------------------------------------------------
        // 2. temperature at 100 Hz (override 100 x 0.1 ms) - the bus allows it
        //--------------------------------------------------------------------
        cfg <= 32'h20; repeat (50) @(posedge clk); reset_book;
        per01 <= 32'd100;
        cfg <= 32'h07;
        #(50_000_000.0);
        cfg <= 32'h00;
        #(2_000_000.0);
        rate = (n_rec[0] - 2) / ((last_ts[0] - first_ts[0]) * TCK * 1e-9);
        $display("TB: temperature override 10.0 ms: %0d records, %.2f Hz", n_rec[0], rate);
        check(rate > 99.5 && rate < 100.5, "temperature sensor polled at 100 Hz by override (the value repeats; the bench shows why)");
        check(bad_seq == 0 && bad_flags == 0, "100 Hz run: no gaps, no flags");
        per01 <= 32'd0;

        //--------------------------------------------------------------------
        // 3. motor
        //--------------------------------------------------------------------
        cfg <= 32'h20; repeat (50) @(posedge clk); reset_book; mot_n = 0;
        cfg <= 32'h10;                                 // motor records only
        mper <= 32'd1008;                              // 100 kHz PWM in simulation (short)
        mcfg <= {1'b0, 7'd0, 8'd2, 16'd50};            // disarmed, watchdog 2 ms, burst 5.0 ms
        send_cmd(12'd2048, 1'b0, 1'b1, 1'b0, 16'h0101);
        #(200_000.0);
        check(en_pin == 1'b0 && en_hi == 0, "disarmed: EN stays low whatever the command says");
        mcfg <= {1'b1, 7'd0, 8'd2, 16'd50};            // arm
        send_cmd(12'd1024, 1'b0, 1'b1, 1'b0, 16'h0202);  // 25 %
        repeat (20) @(posedge clk);
        en_hi = 0; en_tot = 0; meas = 1'b1;
        #(500_000.0);
        meas = 1'b0;
        $display("TB: EN duty measured %.2f %% for 25 %%", 100.0 * en_hi / en_tot);
        check(en_hi * 100 > en_tot * 24 && en_hi * 100 < en_tot * 26, "EN duty = commanded duty");
        // reversal: dead time, DIR flips only with EN low
        send_cmd(12'd2048, 1'b1, 1'b1, 1'b0, 16'h0303);
        tcmd = ts;
        #(300_000.0);
        check(dir_pin == 1'b1, "DIR followed the reversal");
        check(dir_while_en == 0, "DIR never changed while EN was high");
        // refresh within the watchdog
        send_cmd(12'd2048, 1'b1, 1'b1, 1'b0, 16'h0404);
        #(1_000_000.0);
        check(mot_status[13] == 1'b1, "still driving after a refresh inside the watchdog");
        #(2_500_000.0);
        check(mot_status[13] == 1'b0 && mot_status[16] == 1'b1, "watchdog stopped the motor 2 ms after the last command");
        // burst
        send_cmd(12'd4095, 1'b1, 1'b1, 1'b1, 16'h0505);
        #(2_000_000.0);
        check(en_pin == 1'b1, "burst at 100 %: EN high");
        #(4_000_000.0);
        check(en_pin == 1'b0, "burst over after 5.0 ms");
        // disarm while driving
        send_cmd(12'd2048, 1'b1, 1'b1, 1'b0, 16'h0606);
        #(200_000.0);
        mcfg <= {1'b0, 7'd0, 8'd2, 16'd50};
        #(200_000.0);
        check(en_pin == 1'b0, "disarm drops EN at once");
        #(2_000_000.0);
        // records: 0x0202 applied, 0x0303 (waited), 0x0404, wd stop, 0x0505 burst, burst end, 0x0606, disarm stop
        // (the 0x0101 command sent while disarmed is not applied and leaves no record)
        $display("TB: %0d motor records", mot_n);
        for (k = 0; k < mot_n && k < 32; k = k + 1)
            $display("TB:   motor record %0d: t = %0d, duty %0d, flags %b, tag %h", k, mot_ts[k], mot_pl[k][11:0], mot_pl[k][23:16], mot_pl[k][39:24]);
        check(mot_n == 8, "one record per applied command and per stop (8)");
        check(mot_pl[1][39:24] == 16'h0303 && mot_pl[1][22] == 1'b1, "reversal record: tag echoed, 'waited for the direction change' set");
        check(mot_ts[1] - tcmd >= 10_080 && mot_ts[1] - tcmd < 10_200, "reversal applied one dead time after the command");
        check(mot_pl[3][20] == 1'b1, "watchdog stop record");
        check(mot_pl[5][19] == 1'b1 && (mot_ts[5] - mot_ts[4]) >= 32'd504_000 && (mot_ts[5] - mot_ts[4]) <= 32'd504_002,
              "burst end record 5.0 ms (504,000 cycles) after its start");
        check(mot_pl[7][21] == 1'b1, "disarm stop record");

        $display("TB: finished (Part 2), %0d failure(s)  ->  RESULT: %0s", fails, fails ? "FAIL" : "ALL PASS");
        $finish;
    end
endmodule
