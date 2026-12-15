# Sensor and lens

The schematic uses a **CMOSIS/ams CMV300** image sensor, although the schematic labels it "CVM300," apparently a typo. (Source: `Sensor_Board_Schematic.pdf`)

Key sensor specifications:

- 640 × 480 output resolution, approximately 0.3 MP
- 648 × 488 effective pixels including reference pixels
- 7.4 µm pixel pitch
- 1/3-inch optical format
- Global shutter
- Four-channel LVDS or parallel CMOS output
- Available in monochrome and Bayer-color versions; the schematic does **not** give the suffix needed to identify which one was installed. (Source: CMV300 datasheet)

The lens is also identified. The schematic lists:

- Lens: `V-4406.3-2.0-IRC-IP-5MP`
- Holder: `V-LH07`

The corresponding Marshall production part appears to be `V-4406.3-2.0-IRC-LP-5MP`; the schematic's `IP` is likely a typo for `LP`. Its specifications are:

- **Focal length:** 6.3 mm
- **Aperture:** f/2.0, fixed iris
- **Mount:** M12
- **Focus:** Fixed/manual mechanical positioning
- **IR filter:** 660 nm IR-cut coating
- **Lens construction:** Five elements in five groups
- **Back focal length:** 2.25 mm
- **Lens rating:** 5 MP
- **Designed sensor format:** up to 1/2.5 inch
- Manufacturer-stated field of view on a 1/2.5-inch sensor: 51.2° horizontal, 38.8° vertical, 63.6° diagonal. (Source: Marshall lens specifications)

Because the CMV300 is a smaller 1/3-inch sensor, the board's actual field of view would be narrower, roughly **42° horizontal × 32° vertical**, assuming normal rectilinear projection. The IR-cut lens suggests that a color CMV300 may have been intended, but the schematic alone does not prove that.
