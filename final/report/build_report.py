import re, html, sys, markdown, pathlib
root = pathlib.Path(sys.argv[1])
rep = root / "report"
md = (rep / "final_report.md").read_text(encoding="utf-8")
L = md.split("\n"); out = []
for k, line in enumerate(L):
    if line.startswith("- ") and k and L[k-1].strip() and not L[k-1].startswith(("- ", "  ")):
        out.append("")
    out.append(line)
md = "\n".join(out)
body = markdown.markdown(md.replace("<!--CODE-->", "@@CODE@@"), extensions=["tables", "fenced_code", "sane_lists"])
def fig(m):
    alt, src = html.unescape(m.group(1)), m.group(2)
    n = re.match(r"Fig\. (\d+)\.", alt)
    k = int(n.group(1)) if n else 0
    cls = "half" if k <= 4 else {6: "eye", 9: "wide", 10: "wide", 11: "wide"}.get(k, "full")
    return f'<figure class="{cls}"><img src="{src}"><figcaption>{html.escape(alt)}</figcaption></figure>'
body = re.sub(r'<p><img alt="([^"]*)" src="([^"]*)" ?/?></p>', fig, body)
written = ["SensorBoard_Top.v", "CMV300_Subsystem.v", "CMV300_Lvds.v", "CMV300_LvdsCapture.v", "CMV300_Capture.v",
           "CMV300_Ctrl.v", "CMV300_Spi.v", "Sensor_Sequencer.v", "I2C_Transmit.v", "Motor_PWM.v"]
given = ["CMV300_CaptureCore.v", "CMV300_WriteDma.v", "CMV300_ReadDma.v", "CMV300_FrameRing.v"]
py = ["final_part1.py", "final_part2.py", "cmv300.py", "sensor_board.py", "fp_api.py"]
allv = {p.name for p in (root / "hdl").glob("*.v")}
assert allv == set(written + given), allv ^ set(written + given)
parts = []
for i, (d, f) in enumerate([("hdl", f) for f in written + given] + [("python", f) for f in py]):
    src = (root / d / f).read_text(encoding="utf-8", errors="replace").expandtabs(4)
    tag = " (course-supplied)" if f in given else ""
    parts.append(f'<h3 class="code{" first" if i == 0 else ""}">A{i+1}. {d}/{f}{tag} — {src.count(chr(10))+1} lines</h3><pre class="code">{html.escape(src)}</pre>')
body = body.replace("<p>@@CODE@@</p>", "\n".join(parts))
css = """
@page { size: letter; margin: 0.7in 0.75in; }
body { font-family: 'Segoe UI', Calibri, Arial, sans-serif; font-size: 10pt; line-height: 1.32; color: #111; }
h1 { font-size: 16pt; margin: 0 0 4pt; } h2 { font-size: 13pt; margin: 14pt 0 5pt; border-bottom: 1px solid #999; padding-bottom: 2pt; }
h2 { break-after: avoid; } h3 { break-after: avoid; }
p { margin: 4pt 0; } ul { margin: 3pt 0 5pt; padding-left: 18pt; } li { margin: 1.5pt 0; }
table { border-collapse: collapse; margin: 5pt 0 8pt; font-size: 8.6pt; width: 100%; break-inside: avoid; }
th, td { border: 1px solid #aaa; padding: 2pt 4pt; vertical-align: top; } th { background: #eee; text-align: left; }
blockquote { margin: 6pt 0; padding: 4pt 10pt; border-left: 3px solid #555; background: #f4f4f4; }
hr { border: 0; border-top: 1px solid #ccc; margin: 10pt 0; }
code { font-family: Consolas, monospace; font-size: 9pt; }
figure { margin: 6pt 0; text-align: center; break-inside: avoid; }
figure img { max-width: 100%; } figure.full img { max-width: 88%; } figure.wide img { max-width: 92%; }
figure.eye img { max-width: 62%; } p:has(+ table), p:has(+ ul) { break-after: avoid; }
figure.half { display: inline-block; width: 49%; vertical-align: top; margin: 4pt 0; }
figcaption { font-size: 8.6pt; color: #333; margin-top: 2pt; text-align: left; }
h3.code { font-size: 10pt; break-before: page; margin: 0 0 4pt; font-family: Consolas, monospace; }
pre.code { font-family: Consolas, monospace; font-size: 6.6pt; line-height: 1.18; white-space: pre-wrap; word-break: break-all; margin: 0; }
h2:last-of-type { break-before: page; } h3.code.first { break-before: auto; margin-top: 10pt; }
"""
out = rep / "final_report.html"
out.write_text(f'<!DOCTYPE html><html><head><meta charset="utf-8"><title>ECE 437 Final Project Report</title><style>{css}</style></head><body>{body}</body></html>', encoding="utf-8")
print("wrote", out)
