`timescale 1ns / 1ps
//============================================================================
// Motor_PWM.v - Final Project Part 2b: one Pmod DHB1 channel (EN = PWM, DIR).
//
// The host writes one command word. The FPGA applies it at a known clock edge
// and reports that edge as a motor record (id 7, Sensor_Sequencer.v). The
// record's timestamp is the moment the new EN/DIR reached the pins, on the
// same counter as the frame markers, which makes it the "applied command"
// event for the latency measurement.
//
// Safety rules from the handout:
//   * EN starts low and stays low until WireIn 0x0D[31] (arm) is set.
//   * DIR never changes while EN can be high: a reversal drops EN, waits
//     DEAD/2, flips DIR, waits DEAD/2, and only then applies the new duty.
//   * A stale command stops the motor: no new command within the watchdog
//     time (WireIn 0x0D[23:16] ms, 0 = 200 ms) brings EN low.
//   * A burst (bit 14) runs for exactly WireIn 0x0D[15:0] x 0.1 ms, then EN goes low.
//     The timing is done in hardware, so repeated bursts are identical to the
//     clock cycle; the host's timing doesn't matter.
//
// HOST CONTRACT
//   WireIn 0x0C [11:0] duty (0..4095 = 0..100 % of the PWM period; 4095 = always on), [12] DIR, [13] enable,
//               [14] burst, [15] toggle = "new command" (the FPGA acts on every change of this bit; one
//               UpdateWireIns per command), [31:16] tag (host's choice, e.g. the frame sequence number
//               the command was computed from; echoed in the record)
//   WireIn 0x0D [15:0] burst length in 0.1 ms units, [23:16] watchdog in ms (0 = 200 ms), [24] use channel 2
//               (Pmod pins 7/8 instead of 1/2), [31] arm (0 = EN held low, whatever the command says)
//   WireIn 0x0E [19:0] PWM period in okClk cycles (0 = 5040 = 20 kHz)
//   WireOut 0x31 [11:0] duty applied, [12] DIR pin, [13] EN active, [14] burst running, [15] in dead time,
//               [16] watchdog stopped it, [31:24] commands applied (mod 256)
//
// Motor record payload (8 bytes): bytes 0,1 = duty applied (0 when stopped), byte 2 = flags
//   bit0 driving (EN may be high), bit1 DIR, bit2 burst, bit3 burst ended, bit4 watchdog stop,
//   bit5 disarm stop, bit6 this command waited for a direction change, bit7 0
//   bytes 3,4 = tag, bytes 5..7 = 0
//============================================================================
module Motor_PWM #(
    parameter integer DEAD = 100_800            // 1 ms of dead time around a direction change
)(
    input  wire        clk,                     // okClk
    input  wire        rst,
    input  wire [31:0] cmd,                     // WireIn 0x0C
    input  wire [31:0] cfg,                     // WireIn 0x0D
    input  wire [31:0] per,                     // WireIn 0x0E
    output reg         en_pin = 1'b0,
    output reg         dir_pin = 1'b0,
    output wire        chan2,
    output reg         evt = 1'b0,              // one-clock pulse: a command just reached the pins
    output reg  [63:0] evt_payload = 64'd0,
    output wire [31:0] status
);
    wire        arm   = cfg[31];
    assign      chan2 = cfg[24];
    reg  [31:0] wd_cycles = 32'd20_160_000, burst_cycles = 32'd0;     // registered: no multiplier on the command path
    always @(posedge clk) begin
        wd_cycles    <= ((cfg[23:16] == 8'd0) ? 32'd200 : {24'd0, cfg[23:16]}) * 32'd100_800;
        burst_cycles <= {16'd0, cfg[15:0]} * 32'd10_080;
    end

    // PWM period and threshold, registered
    reg  [19:0] period = 20'd5040;
    always @(posedge clk) period <= (per[19:0] < 20'd16) ? 20'd5040 : per[19:0];

    // command latch on the toggle bit (two flops: WireIns are on okClk already, this just finds the edge)
    reg  tog_d = 1'b0;
    always @(posedge clk) tog_d <= cmd[15];
    wire new_cmd = (cmd[15] != tog_d);

    reg  [11:0] duty = 12'd0;                   // applied
    reg         driving = 1'b0;                 // EN allowed to pulse
    reg         bursting = 1'b0;
    reg  [31:0] tmr = 32'd0;                    // burst / watchdog countdown
    reg  [31:0] dead = 32'd0;                   // dead-time countdown
    reg  [1:0]  dph = 2'd0;                     // 0 none, 1 EN off -> flip DIR, 2 DIR flipped -> apply
    reg  [11:0] p_duty = 12'd0;                 // pending (waiting for the dead time)
    reg         p_dir = 1'b0, p_en = 1'b0, p_burst = 1'b0;
    reg  [15:0] p_tag = 16'd0, tag = 16'd0;
    reg  [19:0] cnt = 20'd0;
    reg  [31:0] thr = 32'd0;
    reg         wd_stop = 1'b0;
    reg  [7:0]  napplied = 8'd0;
    reg         arm_d = 1'b0;

    task report(input [11:0] d, input drv, input dr, input b, input bend, input wds, input dis, input waited, input [15:0] tg);
        begin
            evt <= 1'b1;
            evt_payload <= {24'd0, tg, 1'b0, waited, dis, wds, bend, b, dr, drv, 4'd0, (drv ? d : 12'd0)};
        end
    endtask

    always @(posedge clk) begin
        evt   <= 1'b0;
        arm_d <= arm;
        thr   <= (duty == 12'hFFF) ? {12'd0, period} : ({20'd0, duty} * {12'd0, period}) >> 12;

        // PWM counter
        cnt    <= (cnt >= period - 20'd1) ? 20'd0 : cnt + 20'd1;
        en_pin <= driving && arm && (dph == 2'd0) && ({12'd0, cnt} < thr);

        if (rst) begin
            driving <= 1'b0; bursting <= 1'b0; dph <= 2'd0; duty <= 12'd0; wd_stop <= 1'b0; en_pin <= 1'b0;
        end else if (!arm) begin
            if (arm_d && driving) report(duty, 1'b0, dir_pin, 1'b0, 1'b0, 1'b0, 1'b1, 1'b0, tag);
            driving <= 1'b0; bursting <= 1'b0; dph <= 2'd0; en_pin <= 1'b0;
        end else if (new_cmd) begin
            wd_stop <= 1'b0;
            if (cmd[13] && cmd[12] != dir_pin) begin
                // reversal: EN low now, DIR after DEAD/2, the command after DEAD
                driving <= 1'b0; en_pin <= 1'b0; bursting <= 1'b0;
                p_duty <= cmd[11:0]; p_dir <= cmd[12]; p_en <= cmd[13]; p_burst <= cmd[14]; p_tag <= cmd[31:16];
                dph <= 2'd1; dead <= DEAD / 2;
            end else begin
                dph <= 2'd0;
                duty <= cmd[11:0]; driving <= cmd[13]; bursting <= cmd[13] & cmd[14]; tag <= cmd[31:16];
                tmr <= (cmd[14]) ? burst_cycles : wd_cycles;
                // restart the PWM period only when starting from rest: an update while already driving keeps the
                // running period, so commands faster than one PWM period (tracking at 200 Hz PWM) cannot hold EN high
                if (!driving) cnt <= 20'd0;      // from rest: EN rises at once if the duty is not zero
                napplied <= napplied + 8'd1;
                report(cmd[11:0], cmd[13], dir_pin, cmd[14], 1'b0, 1'b0, 1'b0, 1'b0, cmd[31:16]);
            end
        end else if (dph == 2'd1) begin
            if (dead == 32'd0) begin dir_pin <= p_dir; dph <= 2'd2; dead <= DEAD / 2; end
            else dead <= dead - 32'd1;
        end else if (dph == 2'd2) begin
            if (dead == 32'd0) begin
                dph <= 2'd0;
                duty <= p_duty; driving <= p_en; bursting <= p_en & p_burst; tag <= p_tag;
                tmr <= p_burst ? burst_cycles : wd_cycles;
                cnt <= 20'd0;
                napplied <= napplied + 8'd1;
                report(p_duty, p_en, dir_pin, p_burst, 1'b0, 1'b0, 1'b0, 1'b1, p_tag);
            end else dead <= dead - 32'd1;
        end else if (driving) begin
            if (tmr == 32'd0) begin
                driving <= 1'b0; en_pin <= 1'b0;
                if (bursting) report(duty, 1'b0, dir_pin, 1'b1, 1'b1, 1'b0, 1'b0, 1'b0, tag);
                else begin wd_stop <= 1'b1; report(duty, 1'b0, dir_pin, 1'b0, 1'b0, 1'b1, 1'b0, 1'b0, tag); end
                bursting <= 1'b0;
            end else tmr <= tmr - 32'd1;
        end
    end

    assign status = {napplied, 7'd0, wd_stop, (dph != 2'd0), bursting, driving & arm, dir_pin, duty};
endmodule
