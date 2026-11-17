// Print and scan calibration sheet (plan/5-calibration.md), one page, with the pieces of
// the exam style. Built by ocram/make_calibration.py, which passes the samples and the texts
// to write (sys.inputs.calibration: from ocram/printconfig.py and ocram/calibrate.py) and turns
// the text other than the font samples (instructions, labels) into an image, so that it
// prints whatever the printer does with fonts; the PDF and its layout file are shipped with
// the package.
#import "../typst/omr.typ": *

#let cal = json(bytes(sys.inputs.calibration))
#let truth = cal.truth
#let sample-text = "Q1 0123 @ àé fill"

#set document(title: "OCRAM calibration sheet")
#set text(font: "Libertinus Serif", size: 11pt, fill: ink)
#set par(spacing: 0.9em)
// the exam pages' margins (omr.typ: page-x, page-top, page-bottom), so that the sheet follows the style
#set page(paper: "a4", margin: (x: page-x, top: page-top, bottom: page-bottom), foreground: page-marks("omr-calibration"))

// A font sample, recorded as cal-font: its box from the top of the accents to the bottom
// of the descenders
#let font-sample(label, family, bold) = context {
  let t = text(font: family, weight: if bold { "bold" } else { "regular" },
    size: 8.5pt, top-edge: "ascender", bottom-edge: "descender", sample-text)
  let s = measure(t)
  box(width: s.width, record("cal-font", s.width, s.height, label: label) + t)   // on one line
}

// An exam bubble, recorded as cal-bubble; drawn with the darkest outline sample, so that it
// prints well visible whatever the printer. 5 mm of space on each side: the reading looks
// for crossing-out ink up to 3.4 mm from the centre, which the text before must not reach
#let cal-bubble(label) = h(5mm) + box(width: 4mm, height: 4mm, baseline: 0.9mm, {
  record("cal-bubble", 4mm, 4mm, label: label)
  place(center + horizon, circle(radius: 1.8mm, stroke: 0.6pt + rgb("#1F2937")))
})

// A checkbox ("mark all that apply"), recorded as cal-square: read like the circles
#let cal-square(label) = h(5mm) + box(width: 4mm, height: 4mm, baseline: 0.9mm, {
  record("cal-square", 4mm, 4mm, label: label)
  place(center + horizon, square(size: 3.6mm, stroke: 0.6pt + rgb("#1F2937")))
})

// circles, then squares, a little apart
#let cal-marks(prefix, n) = {
  for i in range(1, n + 1) { cal-bubble(prefix + "-" + str(i)) }
  h(4mm)
  for i in range(1, n + 1) { cal-square(prefix + "-" + str(i)) }
}

// An outline sample: a circle (recorded as cal-outline) and a square
#let outline-sample(n, colour, width) = box(width: 31mm, {
  let stroke = float(width.replace("pt", "")) * 1pt + rgb("#" + colour)
  box(width: 4mm, height: 4mm, baseline: 0.9mm, {
    record("cal-outline", 4mm, 4mm, label: str(n))
    place(center + horizon, circle(radius: 1.8mm, stroke: stroke))
  })
  h(2mm)
  box(width: 4mm, height: 4mm, baseline: 0.9mm, place(center + horizon, square(size: 3.6mm, stroke: stroke)))
  h(2mm)
  text(size: 0.8em, raw(str(n)))
})

// An answer line sample, recorded as cal-line
#let line-sample(n, colour) = box(width: 40mm, {
  box(width: 30mm, height: 3mm, baseline: 1.5mm, {
    record("cal-line", 30mm, 3mm, label: str(n))
    place(top + left, dy: 1.5mm, line(length: 100%, stroke: 0.5pt + rgb("#" + colour)))
  })
  h(2mm)
  text(size: 0.8em, raw(str(n)))
})

#block(width: 100%, fill: accent, inset: (x: 12pt, y: 10pt), radius: 3pt,
  text(fill: white, size: 1.6em, weight: "bold")[Calibration Page])

*1.* In the boxes below write, in capitals, one letter per box starting from the left: first name
*#truth.first_name*, last name *#truth.last_name*; on the student ID line *#truth.identifier*.

#name-boxes()
#v(2mm)
#identifier-line[Student ID]

*2.* Copy this sentence in your normal handwriting: *#truth.cursive*
#layout(size => ruled(size.width, 2))
// room for the descenders of the handwriting, away from the bubbles below
#v(12mm)

// one paragraph per row, apart: a large X must not reach the bubbles of the next row
#[
  #set par(spacing: 2.6em)
  *3.* With the pen students will use: fill these completely
  #cal-marks("fill", 4)

  fill these, then cross each out with a large X extending beyond it
  #cal-marks("cross", 2)

  and leave these empty #cal-marks("empty", 4)
]

*4.* Nothing to do below: outline, line and font samples, read from the scan.

#for (i, (colour, width)) in cal.outlines.enumerate() { outline-sample(i + 1, colour, width) }

#for (i, colour) in cal.lines.enumerate() { line-sample(i + 1, colour) }

#v(3mm)
// the font table: each font in regular and bold, as Typst embeds it
#let fonts = cal.fonts.pairs() + (("code", cal.code-font),)
#grid(columns: (22mm,) + (auto,) * 2, column-gutter: 3mm, row-gutter: 2.5mm,
  ..fonts.map(((key, family)) => (
    text(size: 0.8em, family),
    font-sample(key, family, false), font-sample(key + "-bold", family, true),
  )).flatten())
