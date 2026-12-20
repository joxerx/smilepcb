# Two-layer STM32F072 and reverse RGB assembly

This checklist covers the built-in paired-trunk circuit with per-key RGB. Use the BOM, cable orientation, schematics, PCB and firmware from the same run. A separate path that imports a donor core preserves its own passives, LED pad numbering and GPIO allocation. Imported assemblies require their own review.

## Power and USB

Use the complete [Unified Daughterboard C5-JSH at 2b6c52a](https://github.com/Unified-Daughterboard/UDB-C-JSH/tree/2b6c52aa2de6f9f60ca99c6250e4bdf01e8f4eea). J2 pin 1 brings fused VBUS to +5V, 2 and 3 carry D- and D+, 4 is GND. Verify continuity at both ends of the installed cable. CC resistors, TVS, ESD protection and the fuse are on this daughterboard. A bare USB breakout is insufficient. The main PCB regulates 3.3 V locally with the [AP2112K-3.3](https://www.diodes.com/assets/Datasheets/AP2112.pdf#page=8). IN and EN go to +5 V, pin 4 stays open. Use low ESR 1 uF capacitors close to IN and OUT.

Use [DS9826 fig. 13](https://www.st.com/resource/en/datasheet/stm32f072cb.pdf#page=49) with the LQFP48 pin table and [AN4080, page 28](https://www.st.com/resource/en/application_note/an4080-getting-started-with-stm32f0x1x2x8-hardware-development-stmicroelectronics.pdf#page=28). All supply domains use the common +3V3 rail. Each local capacitor returns to GND with a short loop.

| Domain | Pin | Local components |
| --- | --- | --- |
| VDD | 24, 48 | 100 nF per pair, one 4.7 uF reservoir |
| VDDIO2 | 36 | 100 nF and a separate 4.7 uF reservoir |
| VDDA | 9 | 10 nF and 1 uF |
| VBAT | 1 | +3V3, 100 nF, no battery |
| VSSA, VSS | 8, 23, 35, 47 | GND |
| NRST | 7 | 10 kOhm to +3V3, 100 nF to GND |
| BOOT0 | 44 | 10 kOhm to GND, accessible test point |

PA11 and PA12 carry D- and D+. HSI48 with CRS uses USB SOF. Verify enumeration, oscillator startup and DFU on a sample. PA13 and PA14 remain available for SWD. Check test probe access and BOOT0 assertion during reset.

## Switched RGB rail

[TPS22917, sections 7 and 9.3.2](https://www.ti.com/lit/ds/symlink/tps22917.pdf#page=15) specifies the timing capacitor between CT (4) and VIN (1). At 5 V and 10 nF, typical time to 90% is about 40 ms. ON has a 100 kOhm pull-down. QOD connects through 1 kOhm to the switched output. Check VIN with 1 uF, VOUT with 10 uF plus 100 nF per LED. Check the actual ramp, discharge and rapid reconnect with all LEDs installed.

[SN74AHCT1G126DBV](https://www.ti.com/lit/ds/symlink/sn74ahct1g126.pdf) runs on the unswitched 5 V rail with 100 nF bypass. Its 2 V minimum high threshold suits a 3.3 V STM32. OE is active high. Pull-downs hold OE, input and first DIN low at boot. The output drives the first DIN through 330 Ohm. Keep data disabled during power transitions. Check for backfeed during USB suspend.

Buy [SK6812MINI-E-012, B/1](https://datasheet.lcsc.com/datasheet/pdf/0907a34a701b4aef568078003f6e9eae.pdf?productCode=C5149201#page=5) for this footprint. Pads 1 through 4 are GND, DIN, switched VDD, DOUT. The [Rev02 drawing](https://cdn-shop.adafruit.com/product-files/4960/4960_SK6812MINI-E_REV02_EN.pdf#page=4) uses different numbers. Confirm the package marker and emitting face before assembly. Each DOUT feeds the next DIN. Leave the final DOUT open. Nominal QMK bit period is 1.25 us with 0.35 and 0.90 us high intervals, reset 300 us. Measure the actual waveform at the first and last LEDs.

[1N4148WS](https://www.diodes.com/part/view/1N4148WS) in SOD-323 uses the cathode toward ROW for COL2ROW. Each switch connects COL to its own KEY node. Verify the diode stripe during assembly and test the matrix and LED order with the matching QMK map.

## Bench gates before production

- Confirm MLCC effective capacitance over voltage bias, temperature and tolerance, especially 4.7 uF at 3.3 V and 10 uF at 5 V. Choose exact orderable components with voltage headroom. The nominal BOM leaves this selection open.
- Measure VBUS inrush at plug-in and on LED enable, pre-configuration and suspend current, steady and peak full-white current, regulator temperature and voltage at the last LED. Review [USB-IF electrical tests](https://usb.org/document-library/usb-20-electrical-compliance-test-specification). The brightness limit budgets average current. PWM peaks and the initial LDO load need measurement.
- Check the stack-up, USB return path, cable, case, stabilizer sweep, sockets and switch housing clearances. ERC and DRC do not establish impedance, power integrity or physical fit.
