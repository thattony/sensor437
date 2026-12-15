############################################################################
# cmv300_lvds.xdc - CMV300 LVDS outputs (LVDS build only: ./build.sh --lvds,
# vivado/build.tcl adds this file and defines CMV_LVDS).
#
# Same bank-34 pins as the parallel port (xem7310_v1.xdc, commented out there).
# Bank 34's VCCO is 2.5 V on the sensor board (R8), so LVDS_25 inputs with the
# on-chip 100 ohm termination (DIFF_TERM, set on the IBUFDS in CMV300_Lvds.v).
# The clock pair R4/T4 is a clock-capable (MRCC) pin: it drives the BUFIO
# (ISERDES serial clock) and the BUFR /3 (word clock) in this bank's region.
############################################################################
set_property PACKAGE_PIN R6  [get_ports CVM300_Out1_P]
set_property PACKAGE_PIN T6  [get_ports CVM300_Out1_N]
set_property PACKAGE_PIN W9  [get_ports CVM300_Out2_P]
set_property PACKAGE_PIN Y9  [get_ports CVM300_Out2_N]
set_property PACKAGE_PIN AA5 [get_ports CVM300_Out3_P]
set_property PACKAGE_PIN AB5 [get_ports CVM300_Out3_N]
set_property PACKAGE_PIN T5  [get_ports CVM300_Out4_P]
set_property PACKAGE_PIN U5  [get_ports CVM300_Out4_N]
set_property PACKAGE_PIN U6  [get_ports CVM300_Out_ctrl_P]
set_property PACKAGE_PIN V5  [get_ports CVM300_Out_ctrl_N]
set_property PACKAGE_PIN R4  [get_ports CVM300_Out_clk_P]
set_property PACKAGE_PIN T4  [get_ports CVM300_Out_clk_N]
set_property IOSTANDARD LVDS_25 [get_ports {CVM300_Out1_P CVM300_Out1_N CVM300_Out2_P CVM300_Out2_N CVM300_Out3_P CVM300_Out3_N CVM300_Out4_P CVM300_Out4_N CVM300_Out_ctrl_P CVM300_Out_ctrl_N CVM300_Out_clk_P CVM300_Out_clk_N}]

# LVDS DDR clock: 6 x CLK_IN = 240 MHz at 40 MHz CLK_IN (the fastest case; 150 MHz at 25 MHz).
# The BUFR /3 output (80 MHz) is derived by Vivado.
create_clock -name lvds_clk -period 4.166 [get_ports CVM300_Out_clk_P]

# The data lanes are captured by the ISERDES at a sample point that the eye scan places at run time
# (IDELAY taps), not by a static input-delay budget.
set_false_path -from [get_ports {CVM300_Out1_P CVM300_Out2_P CVM300_Out3_P CVM300_Out4_P CVM300_Out_ctrl_P}]

# The LVDS clock is asynchronous to the board oscillator (and everything derived from it: CLK_IN, MIG ui_clk)
# and to okClk; every crossing is an XPM FIFO or a toggle synchroniser (CMV300_Lvds.v, CMV300_LvdsCapture.v).
set_clock_groups -asynchronous -group [get_clocks -include_generated_clocks lvds_clk] \
                               -group [get_clocks -include_generated_clocks sys_clk] \
                               -group [get_clocks {mmcm0_clk0 okUH0}]
