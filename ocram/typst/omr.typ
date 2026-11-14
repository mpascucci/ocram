// The omr exam style: an exam sheet read optically after the exam.
//
// The exam source imports it and applies `exam` to the whole document:
//
//   #import "build/omr.typ": *
//   #show: exam.with(course: "CP1 – Computer Programming 1", title: "Midterm · Fall 2026",
//                    short: "CP1 Midterm", course-code: "CP1", term-code: "F26", exam-code: "M")
//
// Compiled twice from Python (omr/build.py): the proof-reading exam PDF, and the
// solutions PDF with `sys.inputs.solutions = "1"`. In the proof-reading exam PDF
// every box the reading needs (identification boxes, bubbles, answer areas,
// markers, QR square, footer) records its position in a `metadata` labelled
// <omr>, in mm from the top-left corner of the page; Python reads them with
// typst.query and writes the layout file; questions and sub-questions record their
// text and solutions too (the items file). The solutions PDF records nothing.
//
// Questions: #question-block(title: ...)[...] holding sub-questions, one function per type
// (#multiple-choice, #fill-gaps, #open-question, #drawing), free content between them.

#let solutions = sys.inputs.at("solutions", default: "0") == "1"

// ---- Palette and print settings --------------------------------------------
// box-gray, rule-gray and outline come from the print settings (omr/printconfig.py)
#let accent = rgb(sys.inputs.at("accent", default: "#1E40AF"))   // the exam's main colour
#let light-accent = sys.inputs.at("accent-light", default: "0") == "1"   // a light colour (gui settings)
// text in the colour (section titles, part letters...): always the dark colour of its hue, more readable
#let accent-text = rgb(sys.inputs.at("accent-dark", default: sys.inputs.at("accent", default: "#1E40AF")))
#let on-accent = if light-accent { black } else { white }                   // text on a fill of the colour
#let ink = rgb("#1F2937")
#let muted = rgb("#6B7280")
#let code-bg = rgb("#F3F4F6")
#let row-alt = accent.lighten(95%)
#let solution-red = rgb("#B91C1C")
#let box-gray = rgb(sys.inputs.at("box-gray", default: "#9CA3AF"))   // boxes, bubbles, frames
#let rule-gray = rgb(sys.inputs.at("rule-gray", default: "#D1D5DB")) // answer lines
#let outline = float(sys.inputs.at("outline", default: "0.4")) * 1pt // bubble and box outlines
#let font = sys.inputs.at("font", default: "Libertinus Serif")

// ---- Positions ----------------------------------------------------------------
#let question-counter = counter("omr-question")
#let part-counter = counter("omr-part")
#let in-part = state("omr-in-part", false)
// how many sub-questions the current question has (set by #question-block before them): one
// prints no letter and is recorded as the question's item ("Q3", not "Q3a")
#let sub-total = state("omr-sub-total", 0)

// The current question and sub-question ("" outside a sub-question, or in a question's only
// one), as text
#let current-item() = {
  let q = question-counter.get().first()
  let p = part-counter.get().first()
  (question: if q > 0 { str(q) } else { "" },
   part: if in-part.get() and p > 0 and sub-total.get() > 1 { numbering("a", p) } else { "" },
   in-part: in-part.get())
}

#let entry(kind, page, x, y, w, h, label: "", correct: false, item: (question: "", part: "", in-part: false)) = {
  [#metadata((kind: kind, page: page, x: x.mm(), y: y.mm(), w: w.mm(), h: h.mm(),
              label: label, correct: correct, question: item.question, part: item.part,
              in-part: item.at("in-part", default: false))) <omr>]
}

// Records a box of size w × h whose top-left corner is here
#let record(kind, w, h, label: "", correct: false) = if not solutions {
  context {
    let pos = here().position()
    entry(kind, pos.page, pos.x, pos.y, w, h, label: label, correct: correct, item: current-item())
  }
}

// The grading of the current sub-question; prints nothing
#let grading(error_budget, weight, bonus) = if not solutions {
  context [#metadata((kind: "grading", error_budget: error_budget, weight: weight, bonus: bonus, ..current-item())) <omr>]
}

// ---- Corner markers and QR square -------------------------------------------
// ArUco DICT_4X4_50, IDs 0–3 (top-left, top-right, bottom-right, bottom-left):
// 6×6 cells row by row from the top, 1 = black. From omr/make_markers.py.
#let marker-bits = (
  "111111101001110101111001111011111111",
  "111111111111100001101101101011111111",
  "111111111001111001111011100101111111",
  "111111101101101101110111110011111111",
)
#let marker-size = 10mm
#let marker-edge = 10mm   // from the paper edge
#let qr-size = 14mm       // drawn by Python in the exam copies PDF only

#let marker(bits) = {
  let cell = marker-size / 6
  for (i, b) in bits.clusters().enumerate() {
    if b == "1" {
      // a little larger than the cell, so that no hairline shows between cells
      place(top + left, dx: calc.rem(i, 6) * cell, dy: calc.quo(i, 6) * cell,
        rect(width: cell + 0.03mm, height: cell + 0.03mm, fill: black, stroke: none))
    }
  }
}

#let page-marks(exam-id) = context {
  let (pw, ph) = (page.width, page.height)
  let far-x = pw - marker-edge - marker-size
  let far-y = ph - marker-edge - marker-size
  let corners = ((marker-edge, marker-edge), (far-x, marker-edge), (far-x, far-y), (marker-edge, far-y))
  let n = here().page()
  for (id, (x, y)) in corners.enumerate() {
    place(top + left, dx: x, dy: y, marker(marker-bits.at(id)))
    entry("marker", n, x, y, marker-size, marker-size, label: str(id))
  }
  // the QR square at the bottom right, its bottom aligned with the markers
  entry("qr", n, far-x - 6mm - qr-size, ph - marker-edge - qr-size, qr-size, qr-size,
    label: exam-id + "/" + str(n))
}

// ---- Question texts -----------------------------------------------------------
// The text of each question and part, with its solutions, goes to the items file
// (omr/items.py: shown while grading, given to the local model). Answer space and
// multiple choice put a `text-mark` in the content, read by `plain`; what they
// draw is labelled <omr-visual> and skipped.
#let area-mark = "\u{1}"   // where an answer area is, in the item text (omr/items.py)

#let text-mark(text: "", solution: none, sketch: false, kind: none) = metadata((omr-text: text,
  omr-solution: solution, omr-sketch: sketch, omr-kind: kind))
#let visual(body) = [#body <omr-visual>]

// Content as plain text: code in backticks, list items on their own lines
#let plain(c) = {
  if c == none { return "" }
  if type(c) == str { return c }
  if type(c) != content { return repr(c) }
  if c.has("label") and c.label == <omr-visual> { return "" }
  let f = c.func()
  if f == metadata { return if type(c.value) == dictionary { c.value.at("omr-text", default: "") } else { "" } }
  if f == raw { return if c.at("block", default: false) { "\n```\n" + c.text + "\n```\n" } else { "`" + c.text + "`" } }
  if f == text { return c.text }
  if f == [ ].func() { return " " }
  if f == linebreak { return "\n" }
  if f == parbreak { return "\n\n" }
  if f == smartquote { return if c.double { "\"" } else { "'" } }
  if f == enum.item or f == list.item { return "\n- " + plain(c.body) + "\n" }
  if f == table.cell { return plain(c.body) + " | " }
  // math as text: $7 times 6 =$ → "$7 × 6 =$" (a symbol is an element of its own, its character in `text`)
  if repr(f) == "symbol" { return c.text }
  if f == math.equation { return "$" + plain(c.body) + "$" }
  if f == math.attach {
    return plain(c.base) + if c.at("t", default: none) != none { "^" + plain(c.t) } else { "" }
      + if c.at("b", default: none) != none { "_" + plain(c.b) } else { "" }
  }
  if f == math.frac { return plain(c.num) + "/" + plain(c.denom) }
  if f == math.root { return "sqrt(" + plain(c.radicand) + ")" }
  if c.has("children") { return c.children.map(plain).sum(default: "") }   // [] (empty) too
  if c.has("body") { return plain(c.body) }
  if c.has("child") { return plain(c.child) }
  ""
}

// The text-marks in content, in order
#let marks-of(c) = {
  if type(c) != content or (c.has("label") and c.label == <omr-visual>) { return () }
  if c.func() == metadata {
    return if type(c.value) == dictionary and "omr-text" in c.value { (c.value,) } else { () }
  }
  if c.has("children") { return c.children.map(marks-of).join() }
  if c.has("body") { return marks-of(c.body) }
  if c.has("child") { return marks-of(c.child) }
  ()
}

// ---- Checking what was written ----------------------------------------------------
// The structure is checked when a function is called (a panic there names the line of the
// exam source that called it), by walking the content it was given.

// The children of content, unlabelled sequences flattened (an #if, a [...] inside [...])
#let flat(c) = {
  if c == none { return () }
  if type(c) == array { return c.map(flat).join(default: ()) }
  if type(c) == content and c.func() == [].func() and c.at("label", default: none) == none {
    return c.children.map(flat).join(default: ())
  }
  (c,)
}

// The first piece of content in `c` for which `pred` holds (none if none); not inside
// content for which `stop` holds
#let find(c, pred, stop: c => false) = {
  if type(c) == array {
    for x in c { let f = find(x, pred, stop: stop); if f != none { return f } }
    return none
  }
  if type(c) != content { return none }
  if pred(c) { return c }
  if stop(c) { return none }
  for v in c.fields().values() {
    if type(v) in (content, array) { let f = find(v, pred, stop: stop); if f != none { return f } }
  }
  none
}

#let count-of(c, pred) = {
  if type(c) == array { return c.map(x => count-of(x, pred)).sum(default: 0) }
  if type(c) != content { return 0 }
  if pred(c) { return 1 }
  c.fields().values().filter(v => type(v) in (content, array)).map(v => count-of(v, pred)).sum(default: 0)
}

#let space-func = [ ].func()
#let label-of(c) = if type(c) == content { c.at("label", default: none) } else { none }
#let is-sub(c) = label-of(c) == <omr-sub>
#let is-skipped(c) = label-of(c) == <omr-skipped>
#let is-question(c) = label-of(c) == <omr-question>
#let mark-value(c, key) = if type(c) == content and c.func() == metadata and type(c.value) == dictionary {
  c.value.at(key, default: none) } else { none }
#let is-blank(c) = mark-value(c, "omr-kind") == "blank"
#let is-correct(c) = mark-value(c, "omr-correct") != none
// what a sub-question tells its #question-block (the metadata first in its content)
#let sub-info(c) = c.children.first().value.omr-sub

// A short quote of some text, for the error messages
#let quote(s) = {
  let s = s.replace(area-mark, "").replace(regex("\s+"), " ").trim()
  "“" + (if s.clusters().len() > 40 { s.clusters().slice(0, 40).join() + "…" } else { s }) + "”"
}

// #blank and #correct written inside backticks are printed as code, not made into gaps
#let check-raw(c) = {
  let r = find(c, x => x.func() == raw and (x.text.contains("#blank[") or x.text.contains("#correct[")))
  if r != none {
    let name = if r.text.contains("#blank[") { "#blank" } else { "#correct" }
    panic(name + " inside backticks is printed as text, not as a " + (if name == "#blank" { "gap" } else { "correct option" })
      + ": write it outside the code, e.g. " + (if name == "#blank" { "`7 // 2` #blank[`3`]" } else { "#correct[`x = 1`], not `#correct[x = 1]`" })
      + " (in " + quote(r.text) + ")")
  }
}

#let no-blank(c, where) = if find(c, is-blank) != none {
  panic("#blank " + where + ": a gap goes only in the text of #fill-gaps (the first block), one #blank[answer] per gap")
}
#let no-correct(c, where) = if find(c, is-correct) != none {
  panic("#correct " + where + ": it marks the right options, in the options block of #multiple-choice only")
}

// The arguments of a sub-question function: every argument named (the known ones are its
// parameters; any other lands in `args`), then `lo` to `hi` blocks
#let check-args(name, accepted, args, lo, hi, blocks) = {
  for (k, _) in args.named() {
    panic(name + " has no argument " + k + ": it takes " + accepted.map(a => a + ":").join(", ")
      + (if k in ("max", "points") { " (the points: error-budget: and weight:)" } else { "" }))
  }
  for p in args.pos() {
    if type(p) != content {
      if name == "#multiple-choice" {
        panic("#multiple-choice takes no shape argument (" + repr(p) + "): one #correct makes it one answer, "
          + "two or more make it mark all that apply")
      }
      panic(name + ": every argument is named (" + repr(p) + "): it takes " + accepted.map(a => a + ":").join(", "))
    }
  }
  let n = args.pos().len()
  if n < lo or n > hi {
    panic(name + " takes " + blocks + ": found " + str(n) + " block" + (if n == 1 { "" } else { "s" }))
  }
}

#let check-number(name, key, v, whole: false) = if v != auto and v != none {
  if type(v) not in (int, float) or v <= 0 or (whole and type(v) != int) {
    panic(name + ": " + key + ": must be a " + (if whole { "whole " } else { "" }) + "number above 0, not " + repr(v))
  }
}

// ---- Answer space -------------------------------------------------------------
#let line-gap = 9mm   // between answer lines
#let page-top = 29mm      // margins of the exam pages (#exam): a drawing fits between them. Was 32 and 30 mm: the running
#let page-bottom = 27mm   // header (3 mm above the body) stays under the corner squares (end at 20 mm); the body ends 3 mm above the QR square (273 mm)
#let page-x = 17.5mm   // was 23 mm (body 164 mm): 175 mm wide, the corner markers (10-20 mm) are in the bands above and below it

#let solution-block(body) = block(width: 100%, inset: (left: 8pt, y: 4pt),
  stroke: (left: 2pt + solution-red), fill: solution-red.lighten(95%),
  text(fill: solution-red, body))

// A comment in the solutions PDF only (after multiple choice and fill the gaps)
#let comment-text(body) = if solutions and body != none { block(above: 0.6em, text(fill: solution-red, size: 0.9em, body)) }

// A thin gray square grid (5 mm) filling a frame of this size (grid: true on #drawing and #open-question). Put it
// after the frame's `record`, which must come first.
#let grid-overlay(width, height) = {
  let step = 5mm
  for k in range(1, calc.ceil(width / step)) {
    place(top + left, dx: k * step, line(angle: 90deg, length: height, stroke: 0.3pt + rule-gray))
  }
  for k in range(1, calc.ceil(height / step)) {
    place(top + left, dy: k * step, line(length: width, stroke: 0.3pt + rule-gray))
  }
}

// `lines` ruled lines in a gray frame, its bottom edge the last one; ruled: false, the same
// frame without lines (room to work out an expression, still transcribed); grid: true, the same
// frame with the thin 5 mm grid in place of the lines (still transcribed)
#let answer-lines(width, lines, ruled: true, grid: false) = block(breakable: false, width: 100%,
    height: lines * line-gap, stroke: 0.5pt + box-gray, {
  record("answer-area", width, lines * line-gap)
  if grid { grid-overlay(width, lines * line-gap) }
  else if ruled {
    for k in range(1, lines) {
      place(top + left, dy: k * line-gap, line(length: 100%, stroke: 0.5pt + rule-gray))
    }
  }
})
#let ruled(width, lines) = answer-lines(width, lines)   // the calibration sheet's answer line

// A gap as long as its answer has characters × gap-char (the room of one handwritten letter, 5 mm),
// plus 5 mm, at least gap-min, rounded up to a multiple of gap-round (1 mm; never shorter than that):
// the font and its size don't enter. `width: 5cm`: that long. In the solutions PDF the answer is in
// its place: #blank[42]. In the text of #fill-gaps only. The last thing of a list item, it runs on to
// the end of the line (#fill-gaps rebuilds those, `fill: true`). gap-char (mm), gap-min (cm) and
// gap-round (mm) come from the user settings (omr/gui/settings.py), as gap-height (mm, the height of a gap) and gap-pad (mm): the space
// before and after a gap (none after one that runs on to the end of the line).
#let gap-char = float(sys.inputs.at("gap-char", default: "5")) * 1mm   // handwriting room per character of the answer
#let gap-round = float(sys.inputs.at("gap-round", default: "1")) * 1mm   // gaps come in multiples of this
#let gap-min = float(sys.inputs.at("gap-min", default: "1.5")) * 1cm
#let gap-pad = float(sys.inputs.at("gap-pad", default: "1")) * 1mm
#let gap-boxed = sys.inputs.at("gap-boxed", default: "0") == "1"   // a frame instead of a ruled line
#let gap-height = float(sys.inputs.at("gap-height", default: "7.5")) * 1mm   // the height of a gap (its box, the room to write in)
#let gap-mark(body, width) = metadata((omr-text: " " + area-mark, omr-solution: plain(body).trim(),
  omr-sketch: false, omr-kind: "blank", omr-body: body, omr-width: width))
// what a gap draws, with the space before and after it (in a code line too: the crops take it)
#let gap-draw(body, width, fill) = {
  // ruled: a line at the bottom; boxed: a frame (a run-on gap is two boxes, `open: "left"` the first part, `"right"` the rest, without the seam)
  let gap-line(width, rec, open: false) = box(width: width, height: gap-height, baseline: 1.5mm,
    stroke: if gap-boxed { (top: 0.5pt + rule-gray, bottom: 0.5pt + rule-gray,
      left: if open == "right" { none } else { 0.5pt + rule-gray },
      right: if open == "left" { none } else { 0.5pt + rule-gray }) } else { none }, {
    rec
    if not gap-boxed { place(bottom + left, dy: -1.5mm + 0.7mm, line(length: 100%, stroke: 0.5pt + rule-gray)) }
  })
  h(gap-pad, weak: true)
  if solutions {
    box(width: if width == auto { auto } else { width }, text(fill: solution-red, body))
    if not fill { h(gap-pad, weak: true) }
  }
  else { context {
    let len = if width != auto { width } else {
      calc.ceil(calc.max(gap-min, gap-char * plain(body).replace("`", "").trim().clusters().len() + 5mm).mm() / gap-round.mm()) * gap-round
    }
    // a long answer's gap is cut to half a line, so that it stays on the line of its text and never runs past
    // the right margin (a run-on gap, the last thing of its line, then runs on to the margin)
    let len = calc.min(len, (page.width - 2 * page-x) / 2)
    if not fill { gap-line(len, layout(size => record("answer-area", size.width, gap-height))); h(gap-pad, weak: true) }
    else {
      // its length, then what is left of the line (1fr), never broken apart (a word joiner): one area
      gap-line(len, none, open: "left")
      "\u{2060}"
      gap-line(1fr, open: "right", layout(size => context {
        let pos = here().position()
        entry("answer-area", pos.page, pos.x - len, pos.y, size.width + len, gap-height, item: current-item())
      }))
    }
  } }
}
#let gap(body, width, fill) = { gap-mark(body, width); visual(gap-draw(body, width, fill)) }
#let blank(width: auto, body) = gap(body, width, false)

// The text of #fill-gaps with the gap that ends a list item (only spaces after it) rebuilt to
// run on to the end of the line
#let gap-ends-line(c) = {
  if type(c) != content { return c }
  let f = c.func()
  let blank-of(x) = if type(x) == content and x.has("children") and x.children.len() > 0 and is-blank(x.children.first()) {
    x.children.first().value } else if is-blank(x) { x.value } else { none }
  if f in (enum.item, list.item) {
    let body = c.body
    let kids = if body.has("children") and blank-of(body) == none { body.children } else { (body,) }
    kids = kids.map(gap-ends-line)
    let last = kids.len() - 1
    while last >= 0 and type(kids.at(last)) == content and kids.at(last).func() in (space-func, parbreak) { last -= 1 }
    if last >= 0 {
      let b = blank-of(kids.at(last))
      if b != none { kids.at(last) = gap(b.omr-body, b.omr-width, true) }
    }
    let body = kids.join()
    return if f == enum.item and c.has("number") { enum.item(c.number, body) } else { f(body) }
  }
  if c.has("children") and blank-of(c) == none { return c.children.map(gap-ends-line).join() }
  c
}

// Code in the text of #fill-gaps is on white, not on the gray of code elsewhere (the gaps are read from
// the scan: a gray ground beside them lowers the contrast). Blocks keep a thin frame; the label
// <omr-code> makes the show rules of #exam leave them alone.
#let white-code(body) = {
  show raw.where(block: false): it => if it.at("label", default: none) == <omr-code> { it } else { [#it<omr-code>] }
  show raw.where(block: true): it => if it.at("label", default: none) == <omr-code> { it } else {
    block(width: 100%, stroke: 0.5pt + rule-gray, inset: 6pt, radius: 2pt, [#it<omr-code>]) }
  body
}

// Gaps in code blocks (raw text can't hold a #blank): the text of #fill-gaps with each code
// block that holds `open` rebuilt line by line, each open…close a gap of a line's height, its
// answer as code (in red in the solutions PDF). A line with a gap is as tall as the gap; each
// piece of code is highlighted on its own. The item text is the code with a mark per gap.
#let code-gaps(c, open, close) = {
  if type(c) != content { return c }
  // content without such a code block stays as it is: rebuilt (joined), a #blank would merge into
  // its neighbours and gap-ends-line would no longer see the gap that ends a list item
  if find(c, x => x.func() == raw and x.at("block", default: false) and x.text.contains(open)) == none { return c }
  let f = c.func()
  if f == raw and c.at("block", default: false) and c.text.contains(open) {
    let lang = c.at("lang", default: none)
    // pieces of a line: labelled, without the background box of inline code (#exam)
    let code(s, lang: lang) = [#(if lang == none { raw(s) } else { raw(s, lang: lang) })<omr-code>]
    let marks = ()   // the item text: text-marks and gap marks, in order
    let lines = ()   // what each line draws
    let pending = "\n```\n"
    for (k, line) in c.text.split("\n").enumerate() {
      let drawn = ()
      let rest = line
      while rest.contains(open) {
        let i = rest.position(open)
        let after = rest.slice(i + open.len())
        let j = after.position(close)
        if j == none {
          panic("#fill-gaps: a gap in the code is not closed on its line (" + quote(line) + "): write "
            + open + "answer" + close + "; if " + open + " is part of the code, choose other delimiters, e.g. "
            + "#fill-gaps(gap-delimiters: (\"[[\", \"]]\"))")
        }
        let answer = after.slice(0, j).trim()
        if answer == "" { panic("#fill-gaps: an empty gap in the code (" + quote(line) + "): write its answer between " + open + " and " + close) }
        let before = rest.slice(0, i)
        if before != "" { drawn.push(code(before)) }
        drawn.push(gap-draw(code(answer, lang: "txt"), auto, false))   // red, not highlighted
        marks.push(text-mark(text: pending + before))
        marks.push(gap-mark(code(answer), auto))
        pending = ""
        rest = after.slice(j + close.len())
      }
      if rest != "" or drawn.len() == 0 { drawn.push(code(rest)) }
      pending += rest + "\n"
      lines.push(drawn.join())
    }
    marks.push(text-mark(text: pending + "```\n"))
    return marks.join() + visual(block(width: 100%, stroke: 0.5pt + rule-gray, inset: 6pt, radius: 2pt, {
      set par(justify: false, first-line-indent: 0pt)
      set align(left)
      lines.join(linebreak())
    }))
  }
  if f in (enum.item, list.item) {
    let body = code-gaps(c.body, open, close)
    return if f == enum.item and c.has("number") { enum.item(c.number, body) } else { f(body) }
  }
  if f == [].func() and c.at("label", default: none) == none { return c.children.map(x => code-gaps(x, open, close)).join() }
  c
}

// The top of each block kept together on a page (a question's heading, a run of free content,
// a sub-question), and the end of the first two, for a drawing to measure what comes before
// it in the blocks kept with it. In a `place`, exactly where it is in the flow (plain
// metadata goes with the next element).
#let start-mark(kind) = place([#metadata(kind) <omr-start>])
#let end-mark(kind) = place([#metadata(kind + "-end") <omr-start>])

// A frame without lines, to draw in, `height` high; at most what fits on one page with what
// comes before it in its sub-question and the free content and heading kept with it (what
// follows is not counted: omr build warns if it runs past the bottom margin). Their heights
// are added up wherever they are, so that the blocks fit on one page and move there together.
#let drawing-area(height, grid: false, picture: none) = layout(size => context {
  let pos = here().position()
  let marks = query(selector(<omr-start>).before(here()))
  // its sub-question's start (last), then the runs of free content and the heading before it
  let before = if marks.len() > 0 and marks.last().location().page() == pos.page {
    pos.y - marks.last().location().position().y } else { 0pt }
  let k = marks.len() - 2
  while k >= 1 and marks.at(k).value in ("run-end", "head-end") {
    let (start, end) = (marks.at(k - 1).location().position(), marks.at(k).location().position())
    if start.page == end.page { before += end.y - start.y }
    before += 1.2em.to-absolute()   // the spacing between the blocks
    if marks.at(k - 1).value == "head" { break }
    k -= 2
  }
  let page-body = page.height - page-top - page-bottom
  let h = calc.max(calc.min(height.to-absolute(), page-body - before - 1mm), 0pt)
  block(breakable: false, width: 100%, height: h, stroke: 0.5pt + box-gray, {
    record("answer-area", size.width, h, label: "sketch")
    if picture != none { place(top + left, dx: 2mm, dy: 2mm, image("../" + picture, width: size.width - 4mm, height: h - 4mm, fit: "contain")) }
    if grid { grid-overlay(size.width, h) }
  })
})

// separate-sheet: true (#open-question, #drawing): the answer is written on another sheet. One
// unframed line holds the note; it is recorded as the item's answer area (label "separate"),
// never cut out nor read: the corrector types the score (Grading's manual score). Its wording
// from the user settings (the Exam editor's settings, the gear).
#let separate-text = sys.inputs.at("separate-note", default: "Answer on a separate sheet")
#let separate-note = layout(size => block(breakable: false, width: 100%, height: 8mm, {
  record("answer-area", size.width, 8mm, label: "separate")
  align(horizon, text(fill: muted, style: "italic", separate-text))
}))
// what goes to the items file in place of an answer area (no area mark: nothing is cut out)
#let separate-mark(answer) = text-mark(text: "\n[answer on a separate sheet]\n", solution: answer)
#let check-separate(name, given) = {
  let used = given.filter(((k, v)) => v).map(((k, v)) => k + ":")
  if used.len() > 0 {
    panic(name + ": separate-sheet: true prints no answer space, so it takes no " + used.join(", ")
      + " (the answer is written on another sheet)")
  }
}

// Full answer pages after a sub-question (pages:): ruled lines, or an empty frame (ruled:
// false: transcribed; a drawing: a sketch area, not transcribed); not in the solutions PDF
#let full-pages(n, ruled: true, sketch: false, grid: false) = if not solutions and n != none {
  for i in range(n) {
    pagebreak(weak: true)
    context text(fill: accent-text, weight: "bold")[Answer page – Question #current-item().question]
    // at the top of a page: the page body less the title line
    layout(size => {
      let h = (size.height - 2em).to-absolute()
      if ruled and not sketch and not grid { answer-lines(size.width, calc.floor(h / line-gap)) } else {
        block(breakable: false, width: 100%, height: h, stroke: 0.5pt + box-gray, {
          record("answer-area", size.width, h, label: if sketch { "sketch" } else { "" })
          if grid { grid-overlay(size.width, h) }
        })
      }
    })
  }
  pagebreak(weak: true)
}

// ---- Multiple choice ------------------------------------------------------------
// #correct[...] marks a right option, in the options block of #multiple-choice
#let correct(body) = [#metadata((omr-correct: plain(body).trim()))#body]

#let bubble(kind, label, is-correct) = box(width: 4mm, height: 4mm, baseline: 0.9mm, {
  record(kind, 4mm, 4mm, label: label, correct: is-correct)
  let filled = solutions and is-correct
  let paint = if filled { solution-red } else { box-gray }
  place(center + horizon, if kind == "choice" {
    if filled { circle(radius: 2mm, fill: paint) } else { circle(radius: 1.8mm, stroke: outline + paint) }
  } else {
    if filled { square(size: 3.6mm, fill: paint) } else { square(size: 3.6mm, stroke: outline + paint) }
  })
})

// The options of a #multiple-choice block: (letter, body, correct), from its list items
#let options-of(opts) = {
  let items = flat(opts).filter(c => c.func() not in (space-func, parbreak, linebreak))
  for c in items {
    if c.func() not in (list.item, enum.item) {
      panic("the options block of #multiple-choice holds only list items, one per option (- option, "
        + "- #correct[right option]): found " + quote(plain(c)))
    }
  }
  if items.len() < 2 { panic("#multiple-choice needs at least two options, as list items (- option)") }
  items.enumerate().map(((i, it)) => (numbering("A", i + 1), it.body, find(it.body, is-correct) != none))
}

// ---- Sub-questions ---------------------------------------------------------------
#let bonus-tag = box(fill: accent.lighten(88%), inset: (x: 3pt, y: 2pt), radius: 1.5pt,
  text(fill: accent-text, size: 0.7em, weight: "bold")[BONUS])

#let clean(s) = s.replace(regex("[ \t]+"), " ").replace(regex(" *\n *"), "\n").replace(regex("\n{3,}"), "\n\n").trim()

// The text and solutions of a question or sub-question, for the items file
#let item-record(title, body) = if not solutions {
  let text = clean(plain(body))
  let marks = marks-of(body)
  context {
    let sections = query(heading.where(level: 1).before(here()))
    [#metadata((kind: "item", ..current-item(), title: title, text: text,
                solutions: marks.filter(m => m.omr-solution != none).map(m => m.omr-solution),
                // the solution of each answer area, in order
                areas: marks.filter(m => area-mark in m.omr-text).map(m => m.omr-solution),
                // whether each answer area is a sketch (no lines)
                sketches: marks.filter(m => area-mark in m.omr-text).map(m => m.omr-sketch),
                section: if sections.len() > 0 { plain(sections.last().body) } else { "" })) <omr>]
  }
}

// A block that never splits across pages, unless it is taller than a page body (then it
// would run past the bottom margin). measured: false, never (a drawing: at most a page by
// construction, and measuring it doesn't converge, its height depending on its position).
#let unsplit(above: auto, measured: true, body) = if not measured { block(above: above, width: 100%, breakable: false, body) } else {
  context {
    let h = std.measure(block(width: 100%, body), width: page.width - 2 * page-x).height
    block(above: above, width: 100%, breakable: h > page.height - page-top - page-bottom, body)
  }
}

// Whether content starts with inline text (not a list, a code block, a table...)
#let starts-inline(c) = {
  let first = flat(c).find(x => type(x) == content and x.func() not in (space-func, parbreak, metadata))
  first != none and (first.func() in (text, strong, emph, box, smartquote, h, link, highlight, underline, sub, super)
    or first.func() in (raw, math.equation) and not first.at("block", default: false))
}

// What every sub-question prints and records: the grading, its text and answer space
// (`display`, lettered when its question has several), then its answer pages (`after`).
// `record-body` is what goes to the items file. `region`: the kind of a record of the whole
// block (letter, text and answer space), first inside it: "text-block" for #fill-gaps, graded
// on its whole text. Labelled <omr-sub>, for #question-block.
#let sub-question(name, info, budget, weight, bonus, record-body, display, after: none, measured: true,
                  region: none) = [#{
  metadata((omr-sub: info + (name: name, start: plain(record-body))))
  part-counter.step()
  in-part.update(true)
  item-record("", record-body)
  grading(budget, weight, bonus)
  let content = { if bonus { bonus-tag; h(0.4em) }; display }
  let shown = context if sub-total.get() > 1 {
    let letter = text(fill: accent-text, weight: "bold", numbering("a)", part-counter.get().first()))
    if starts-inline(content) {
      // on the baseline of the first line, even when a gap makes that line taller
      let w = measure(letter).width + 0.5em
      pad(left: w, { box(width: 0pt, move(dx: -w, letter)); content })
    } else { grid(columns: (auto, 1fr), column-gutter: 0.5em, letter, content) }
  } else { content }
  unsplit(above: 1.1em, measured: measured, {
    start-mark("sub")
    if region != none and not solutions {
      place(top + left, layout(size => record(region, size.width, measure(block(width: size.width, shown)).height)))
    }
    shown
  })
  after
  in-part.update(false)
} <omr-sub>]

#let skipped = [#metadata(none) <omr-skipped>]

// #multiple-choice[question][options][comment, optional]: options a list, the right ones
// #correct[...]; one right option: round bubbles, two or more: square boxes (mark all that
// apply). On one line if they fit, else in two columns (columns: a number of columns).
// size: "small" sets the options (not the question) in a smaller font.
#let multiple-choice(error-budget: auto, weight: 1, bonus: false, skip: false, columns: auto, size: "normal", ..args) = {
  let name = "#multiple-choice"
  check-args(name, ("error-budget", "weight", "bonus", "skip", "columns", "size"), args, 2, 3,
    "[question text][options][comment, optional]")
  if skip { return skipped }
  let (txt, opts, comment) = (..args.pos(), none).slice(0, 3)
  check-number(name, "error-budget", error-budget)
  check-number(name, "weight", weight)
  check-number(name, "columns", columns, whole: true)
  if size not in ("normal", "small") { panic("#multiple-choice: size is \"normal\" or \"small\"") }
  for c in (txt, opts, comment) { check-raw(c); no-blank(c, "in #multiple-choice") }
  no-correct(txt, "in the question text of #multiple-choice")
  no-correct(comment, "in the comment of #multiple-choice")
  let options = options-of(opts)
  let right = options.filter(o => o.at(2))
  if right.len() == 0 {
    panic("#multiple-choice has no right option: mark the right options with #correct[...] "
      + "(one: one answer; two or more: mark all that apply)")
  }
  let kind = if right.len() == 1 { "choice" } else { "multichoice" }
  let listed = options.map(((l, b, _)) => "(" + l + ") " + plain(b).trim()).join("\n")
  let mark = text-mark(text: "\n" + (if kind == "multichoice" { "(mark all that apply)\n" } else { "" })
    + listed + "\n", solution: "Correct: " + right.map(((l, b, _)) => l + " (" + plain(b).trim() + ")").join(", "))
  let comment-mark = if comment != none { text-mark(solution: plain(comment).trim()) }
  let boxes = options.map(((l, b, ok)) => box(bubble(kind, l, ok) + h(0.5em) + b))
  if size == "small" { boxes = boxes.map(b => text(size: 0.8em, b)) }
  let grid-of(n) = grid(columns: (1fr,) * n, row-gutter: 0.8em, ..boxes)
  let shown = if columns == auto {
    layout(size => {
      let one = boxes.join(h(1.6em))
      if measure(one).width <= size.width { block(one) } else { block(grid-of(2)) }
    })
  } else { block(grid-of(columns)) }
  sub-question(name, (pages: false), if error-budget == auto { right.len() } else { error-budget }, weight, bonus,
    txt + mark + comment-mark, { txt; shown; comment-text(comment) })
}

// #fill-gaps[text with #blank[answer] gaps][comment, optional]: one point per gap; in a code
// block a gap is <<answer>> (gap-delimiters: the pair, for code that uses << or >>)
#let fill-gaps(error-budget: auto, weight: 1, bonus: false, skip: false, gap-delimiters: ("<<", ">>"), ..args) = {
  let name = "#fill-gaps"
  check-args(name, ("error-budget", "weight", "bonus", "skip", "gap-delimiters"), args, 1, 2, "[text with #blank[answer] gaps][comment, optional]")
  if skip { return skipped }
  let d = gap-delimiters
  if type(d) != array or d.len() != 2 or d.any(x => type(x) != str or x.trim() == "") or d.first() == d.last() {
    panic("#fill-gaps: gap-delimiters: is two different strings, the opening and the closing mark of a gap "
      + "in the code, e.g. (\"<<\", \">>\"), not " + repr(d))
  }
  let (txt, comment) = (..args.pos(), none).slice(0, 2)
  let txt = code-gaps(txt, ..d)
  let left = find(txt, x => x.func() == raw and x.at("block", default: false) and x.text.contains(d.first()))
  if left != none {
    panic("#fill-gaps: a code block with gaps goes directly in the text (or a list item), not inside "
      + "#listing, a box or a table (" + quote(left.text) + ")")
  }
  check-number(name, "error-budget", error-budget)
  check-number(name, "weight", weight)
  for c in (txt, comment) { check-raw(c); no-correct(c, "in #fill-gaps") }
  if find(comment, is-blank) != none {
    panic("#blank in the comment of #fill-gaps (its second block, shown in the solutions PDF only): "
      + "the gaps go in the text, the first block; the answers are inside the #blank")
  }
  let gaps = count-of(txt, is-blank)
  if gaps == 0 { panic("#fill-gaps needs at least one gap: write #blank[answer] where the student writes (<<answer>> in a code block)") }
  let comment-mark = if comment != none { text-mark(solution: plain(comment).trim()) }
  // never split across pages (graded on its whole text block: the build refuses one taller than a page)
  sub-question(name, (pages: false), if error-budget == auto { gaps } else { error-budget }, weight, bonus,
    txt + comment-mark, { white-code(gap-ends-line(txt)); comment-text(comment) }, measured: false, region: "text-block")
}

// #open-question[question][solution]: lines: ruled lines (default 2), ruled: false the same
// room without lines, or pages: full answer pages (only in a #question-block of its own);
// grid: true, a thin gray 5 mm grid in place of the lines (the height still from lines:);
// separate-sheet: true, answered on another sheet (a one-line note, no answer space)
#let open-question(error-budget: 1, weight: 1, bonus: false, skip: false, lines: auto, ruled: true, pages: none,
                   grid: false, separate-sheet: false, ..args) = {
  let name = "#open-question"
  check-args(name, ("error-budget", "weight", "bonus", "skip", "lines", "ruled", "pages", "grid", "separate-sheet"),
    args, 2, 2,
    "[question text][solution]")
  if skip { return skipped }
  let (txt, sol) = args.pos()
  check-number(name, "error-budget", error-budget)
  check-number(name, "weight", weight)
  check-number(name, "lines", lines, whole: true)
  check-number(name, "pages", pages, whole: true)
  if lines != auto and pages != none { panic("#open-question takes lines: or pages:, not both") }
  if type(ruled) != bool { panic("#open-question: ruled: is true or false, not " + repr(ruled)) }
  if type(grid) != bool { panic("#open-question: grid: is true or false, not " + repr(grid)) }
  if grid and not ruled { panic("#open-question takes ruled: false (no lines) or grid: true (a grid), not both") }
  if type(separate-sheet) != bool { panic("#open-question: separate-sheet: is true or false, not " + repr(separate-sheet)) }
  if separate-sheet {
    check-separate(name, (("lines", lines != auto), ("ruled", not ruled), ("pages", pages != none), ("grid", grid)))
    for (c, w) in ((txt, "in the question text"), (sol, "in the solution")) {
      check-raw(c); no-blank(c, w + " of #open-question"); no-correct(c, w + " of #open-question")
    }
    return sub-question(name, (pages: false), error-budget, weight, bonus, txt + separate-mark(plain(sol).trim()),
      { txt; if solutions { solution-block(sol) } else { separate-note } })
  }
  for (c, w) in ((txt, "in the question text"), (sol, "in the solution")) {
    check-raw(c); no-blank(c, w + " of #open-question"); no-correct(c, w + " of #open-question")
  }
  let answer = plain(sol).trim()
  let n = if lines == auto { 2 } else { lines }
  let marks = if pages == none { text-mark(text: "\n" + area-mark + "\n", solution: answer) } else {
    range(pages).map(i => text-mark(text: "\n" + area-mark + "\n",
      solution: if i == 0 { answer } else { "(continued)" })).join()
  }
  let space = if solutions { solution-block(sol) } else if pages == none {
    layout(size => answer-lines(size.width, n, ruled: ruled, grid: grid))
  }
  sub-question(name, (pages: pages != none), error-budget, weight, bonus, txt + marks, { txt; space },
    after: full-pages(pages, ruled: ruled, grid: grid))
}

// #drawing[question][solution]: an empty frame to draw in, height: high (default 6cm, at most
// a page), or pages: full empty pages (only in a #question-block of its own); grid: true draws a
// thin gray 5 mm grid in it; image: "images/x.png" shows an image in it (fitted, centred: a background to draw on). Not transcribed. separate-sheet: true, drawn on another sheet (a
// one-line note, no frame).
#let drawing(error-budget: 1, weight: 1, bonus: false, skip: false, height: auto, pages: none, grid: false,
             image: none, separate-sheet: false, ..args) = {
  let name = "#drawing"
  check-args(name, ("error-budget", "weight", "bonus", "skip", "height", "pages", "grid", "image", "separate-sheet"), args, 2, 2,
    "[question text][solution]")
  if skip { return skipped }
  let (txt, sol) = args.pos()
  check-number(name, "error-budget", error-budget)
  check-number(name, "weight", weight)
  check-number(name, "pages", pages, whole: true)
  if type(grid) != bool { panic("#drawing: grid: is true or false, not " + repr(grid)) }
  if type(separate-sheet) != bool { panic("#drawing: separate-sheet: is true or false, not " + repr(separate-sheet)) }
  if height != auto and pages != none { panic("#drawing takes height: or pages:, not both") }
  if image != none {
    if type(image) != str { panic("#drawing: image: is a file path in quotes, e.g. \"images/tree.png\", not " + repr(image)) }
    if pages != none { panic("#drawing: image: goes in the frame, so it can't be used with pages:") }
  }
  if height != auto and type(height) != length { panic("#drawing: height: is a length, e.g. 6cm, not " + repr(height)) }
  for (c, w) in ((txt, "in the question text"), (sol, "in the solution")) {
    check-raw(c); no-blank(c, w + " of #drawing"); no-correct(c, w + " of #drawing")
  }
  let answer = plain(sol).trim()
  if separate-sheet {
    check-separate(name, (("height", height != auto), ("pages", pages != none), ("grid", grid), ("image", image != none)))
    return sub-question(name, (pages: false), error-budget, weight, bonus, txt + separate-mark(answer),
      { txt; if solutions { solution-block(sol) } else { separate-note } })
  }
  let marks = range(if pages == none { 1 } else { pages }).map(i => text-mark(text: "\n" + area-mark + "\n",
    solution: if i == 0 { answer } else { "(continued)" }, sketch: true)).join()
  let space = if solutions { solution-block(sol) } else if pages == none {
    drawing-area(if height == auto { 6cm } else { height }, grid: grid, picture: image)
  }
  sub-question(name, (pages: pages != none), error-budget, weight, bonus, txt + marks, { txt; space },
    after: full-pages(pages, sketch: true, grid: grid), measured: false)
}

// ---- Questions --------------------------------------------------------------------
// The checks on the free content of a question (anything but its sub-questions)
#let check-free(c) = {
  if find(c, is-question) != none { panic("a #question-block inside a #question-block: close the first one with ] before the next") }
  let s = find(c, is-sub)
  if s != none {
    panic(sub-info(s).name + " inside other content of the #question-block (" + quote(sub-info(s).start)
      + "): each sub-question goes directly in the #question-block, not inside a list, a block or a function")
  }
  check-raw(c)
  no-blank(c, "outside #fill-gaps")
  no-correct(c, "outside #multiple-choice")
}

// The text of a run of free content, for the items file (kind item-extra: given to the
// sub-question after it, or the last one; joined by omr/build.py)
#let extra-record(run, k, n, where) = if not solutions {
  let text = clean(plain(run))
  if text != "" {
    context [#metadata((kind: "item-extra", question: str(question-counter.get().first()),
                        part: if n > 1 { numbering("a", k) } else { "" }, where: where, text: text)) <omr>]
  }
}

// A run of free content: kept with the sub-question after it (sticky), page breaks between
// its blocks
#let free-run(run, sticky) = {
  let flush(chunk) = if chunk.any(x => x.func() not in (space-func, parbreak, linebreak)) {
    block(sticky: sticky, above: 0.8em, width: 100%, { start-mark("run"); chunk.join(); end-mark("run") })
  }
  let chunk = ()
  for c in run {
    if c.func() in (pagebreak, colbreak) { flush(chunk); c; chunk = () } else { chunk.push(c) }
  }
  flush(chunk)
}

// #question-block(title: "Loops")[intro, then the sub-questions, free content between them]
// The only top-level question: no points of its own (they are on the sub-questions); one
// sub-question prints no letter, several a), b)... skip: true leaves the whole question out
// of both PDFs (not numbered, nothing recorded).
#let question-block(title: none, skip: false, ..args) = {
  for (k, _) in args.named() {
    panic("#question-block has no argument " + k + ": it takes title: and skip: only; the points (error-budget:, "
      + "weight:, bonus:) and pages: go on its sub-questions")
  }
  for p in args.pos() {
    if type(p) == str { panic("#question-block: every argument is named: title: " + repr(p)) }
  }
  if args.pos().len() != 1 {
    panic("#question-block takes title: and one block [intro and sub-questions]: found " + str(args.pos().len()) + " blocks")
  }
  if title == none { panic("#question-block needs a title: #question-block(title: \"...\")[...]") }
  if skip { return }
  let kids = flat(args.pos().first())
  // the runs of free content: before the first sub-question (the intro), after each
  let (subs, runs) = ((), ((),))
  for c in kids {
    if is-sub(c) { subs.push(c); runs.push(()) }
    else if not is-skipped(c) { check-free(c); runs.last().push(c) }
  }
  let n = subs.len()
  if n == 0 {
    if kids.any(is-skipped) { return }   // all its sub-questions skipped: the question too
    panic("#question-block " + quote(plain(title)) + " has no sub-question: add #multiple-choice, #fill-gaps, "
      + "#open-question or #drawing inside it")
  }
  if n > 1 and subs.any(s => sub-info(s).pages) {
    panic("pages: only on the only sub-question of its #question-block (" + quote(plain(title))
      + "): the answer pages come after it; put it in a #question-block of its own")
  }
  [#{
    question-counter.step()
    part-counter.update(0)
    sub-total.update(n)
    item-record(title, runs.first().join())
    block(above: 1.6em, below: 0.8em, sticky: true, {
      start-mark("head")
      // the box from the ascender to the descender: the tail of the Q inside it
      context box(fill: accent, inset: (x: 3pt, y: 1.5pt), radius: 1.5pt,
        text(fill: on-accent, weight: "bold", size: 0.85em, top-edge: "ascender", bottom-edge: "descender")[Q#question-counter.get().first()])
      h(0.5em)
      strong(title)
      end-mark("head")
    })
    free-run(runs.first(), true)
    for (k, s) in subs.enumerate() {
      s
      let run = runs.at(k + 1)
      if k < n - 1 {
        extra-record(run.join(), k + 2, n, "before")
        free-run(run, true)
      } else {
        extra-record(run.join(), k + 1, n, "after")
        free-run(run, false)
      }
    }
    sub-total.update(0)
  } <omr-question>]
}

// Sub-questions, #blank and #correct outside a #question-block (checked by #exam on the
// whole document: the message quotes the text, since it can't name the line)
#let check-document(body) = {
  let s = find(body, is-sub, stop: is-question)
  if s != none {
    panic(sub-info(s).name + " outside a #question-block (" + quote(sub-info(s).start) + "): every sub-question goes "
      + "inside a #question-block(title: \"...\")[...]")
  }
  let b = find(body, is-blank, stop: is-question)
  if b != none { panic("#blank[" + b.value.omr-solution + "] outside #fill-gaps: a gap goes only in the text of #fill-gaps") }
  let c = find(body, is-correct, stop: is-question)
  if c != none { panic("#correct[" + c.value.omr-correct + "] outside #multiple-choice: it marks the right options, in the options block of #multiple-choice only") }
}

// ---- Code ----------------------------------------------------------------------
// A code block with line numbers: #listing[```python ...```]
#let listing(body) = {
  show raw.line: it => {
    box(width: 1.4em, align(right, text(fill: accent-text, size: 0.8em, str(it.number))))
    h(0.7em)
    it
  }
  body
}

// ---- Header -------------------------------------------------------------------
#let id-box-w = 3.9mm
#let id-box-h = 6mm

#let id-boxes(kind, n) = box({
  for i in range(n) {
    box(width: id-box-w, height: id-box-h, stroke: outline + box-gray,
      record(kind, id-box-w, id-box-h, label: str(i + 1)))
  }
})

#let small-label(body) = text(size: 0.8em, fill: muted, tracking: 0.04em, upper(body))

// The first and last name boxes, with their labels
#let name-boxes() = grid(columns: (1fr, auto), row-gutter: 1mm,
  small-label[First name], small-label[Last name],
  id-boxes("firstname", 21), id-boxes("lastname", 21))   // was 20 each: the 175 mm body leaves an 11 mm gap between them

// The line for the student identifier, after its label, to the end of the line
#let identifier-line(label) = block(width: 100%, above: 0mm, {
  small-label(label)
  h(0.5em)
  // the writing room above the line (8 mm: capitals fit with room to spare), and 1.5 mm below it
  box(width: 1fr, height: 8mm, baseline: 1.5mm, {
    layout(size => record("identifier", size.width, 8mm))
    place(bottom + left, dy: -1.5mm, line(length: 100%, stroke: 0.5pt + box-gray))
  })
})

#let identification(id-label) = {
  block(width: 100%, fill: accent.lighten(90%), inset: (x: 6pt, y: 5pt), radius: 2pt,
    align(center, text(fill: accent-text, weight: "bold")[Write in CAPITAL LETTERS: one letter per box, starting from the left.]))
  name-boxes()
  v(4mm)
  identifier-line(id-label)
}

// ---- Instructions -----------------------------------------------------------------
// Example bubbles for the instructions, drawn like a student would (not recorded: not read)
#let example-bubble(crossed: false, square: false) = box(width: 2.8mm, height: 2.8mm, baseline: 0.3mm, {
  place(center + horizon, if square { std.square(size: 2.5mm, fill: ink) } else { circle(radius: 1.3mm, fill: ink) })
  if crossed {   // the X beyond the circle, without making the line taller
    place(top + left, line(start: (-0.7mm, -0.7mm), end: (3.5mm, 3.5mm), stroke: 0.8pt + ink))
    place(top + left, line(start: (-0.7mm, 3.5mm), end: (3.5mm, -0.7mm), stroke: 0.8pt + ink))
  }
})

// The default rules for the students (the multiple-choice one only if the exam has some),
// then the exam's own: instructions: default-instructions[Calculators allowed.]
#let default-instructions(..extra) = context {
  let choices = query(<omr>).any(m => m.value.kind in ("choice", "multichoice"))
  list(tight: true,
    [Use a black or blue pen, not a pencil.],
    ..if choices { (
      [Multiple choice: fill the circle #example-bubble() or the square #example-bubble(square: true) completely.],
      [To change an answer, cross it out with an X larger than the circle or the square
        #h(0.3em) #example-bubble(crossed: true) #h(1.8mm) #example-bubble(crossed: true, square: true)],
    ) },
    [Write only in the answer spaces: writing outside them is not read.],
    [Don't write on the QR codes or the black corner squares.],
    [Hand in every page, even blank ones: missing pages get zero points.],
    ..extra.pos())
}

// The instructions box below the identification (none: no box)
#let instructions-box(body) = if body != none {
  block(above: 4mm, width: 100%, inset: (x: 8pt, y: 6pt), radius: 2pt, stroke: 0.6pt + accent.lighten(60%), {
    small-label[Instructions]
    v(1mm, weak: true)
    set text(size: 0.85em)
    set par(justify: false)
    body
  })
}

// ---- The document -------------------------------------------------------------
// ---- Tables ---------------------------------------------------------------------
// #table-style[#table(...)]: the table cards' tables (and anyone's), in nuances of the exam colour.
// A table outside it keeps the defaults: centred, a rule above and below, every other row tinted.
#let table-tint = accent.lighten(85%)          // the header row, the first column
#let table-line = 0.5pt + accent.lighten(55%)  // borders
#let table-look = state("omr-table-look", (position: center, rules: true))   // read by exam's show table

#let table-style(caption: none, show-caption: true, first-column: false, borders: "none",
                 stripes: true, header-colour: false, position: "center", size: "normal",
                 spacing: "normal", align: "left", ..extra, body) = {
  if extra.pos().len() + extra.named().len() > 0 {
    panic("#table-style takes caption:, show-caption:, first-column:, borders:, stripes:, header-colour:, "
      + "position:, size:, spacing:, align: and the table in [ ]; not " + repr(extra))
  }
  for (name, value, options) in (("borders", borders, ("none", "horizontal", "grid")),
      ("position", position, ("center", "left")), ("size", size, ("normal", "small")),
      ("spacing", spacing, ("normal", "compact")), ("align", align, ("left", "center", "right"))) {
    if value not in options { panic("#table-style: " + name + " is one of " + options.map(repr).join(", ")) }
  }
  let tables = if body.func() == table { (body,) } else if body.has("children") {
    body.children.filter(c => c.func() == table) } else { () }
  let header = tables.len() > 0 and tables.first().children.any(c => c.func() == table.header)
  let cell-align = (left: left, center: center, right: right).at(align)
  set table(
    fill: (x, y) => if (header and y == 0) or (first-column and x == 0) { table-tint }
      else if stripes and y > 0 and calc.even(y) { row-alt },
    stroke: if borders == "grid" { table-line } else if borders == "horizontal" { (x: none, y: table-line) } else { none },
    inset: if spacing == "compact" { (x: 3pt, y: 2pt) } else { 5pt },
    align: cell-align)
  show table.cell.where(x: 0): it => if first-column and not (header and it.y == 0) { strong(it) } else { it }
  show table.cell.where(y: 0): it => if header and header-colour { text(fill: accent-text, it) } else { it }
  set text(size: 0.85em) if size == "small"
  let pos = if position == "left" { left } else { center }
  table-look.update((position: pos, rules: borders == "none"))
  if caption == none or not show-caption {
    body
  } else {
    show figure: set block(breakable: true)
    show figure: set std.align(pos)
    show figure.caption: it => text(size: 0.9em, {
      strong[#it.supplement #context it.counter.display(it.numbering)]
      if it.body != [] [: #it.body]
    })
    figure(kind: table, supplement: [Table], caption: if caption == auto { [] } else { caption }, body)
  }
  table-look.update((position: center, rules: true))
}

// #image-style[#image("images/tree.png", width: 50%)]: the image cards' images (and anyone's):
// placed left, centre or right; a caption makes it a figure numbered by Typst ("Figure 1:
// ...", `caption: auto` "Figure 1" alone); show-caption: false keeps the caption in the
// source, not printed. The image is
// called in the exam's file, so that its path is the exam folder's.
#let image-style(caption: none, show-caption: true, position: "center", ..extra, body) = {
  if extra.pos().len() + extra.named().len() > 0 {
    panic("#image-style takes caption:, show-caption:, position: and the image in [ ]; not " + repr(extra))
  }
  if position not in ("center", "left", "right") {
    panic("#image-style: position is one of \"center\", \"left\", \"right\"")
  }
  let pos = (center: center, left: left, right: right).at(position)
  if caption == none or not show-caption {
    std.align(pos, body)
  } else {
    show figure: set std.align(pos)
    show figure.caption: it => text(size: 0.9em, {
      strong[#it.supplement #context it.counter.display(it.numbering)]
      if it.body != [] [: #it.body]
    })
    figure(kind: image, supplement: [Figure], caption: if caption == auto { [] } else { caption }, body)
  }
}

// The exam's date, "2026-12-15" (the editor's date picker): "15 December 2026"; none: nothing
#let exam-date(date) = {
  if date == none or date == "" { return none }
  let parts = if type(date) == str { date.split("-") } else { () }
  if parts.len() != 3 or parts.any(p => p.len() == 0 or p.codepoints().any(c => c not in "0123456789")) {
    panic("exam.with(date: ...) is a date written \"YYYY-MM-DD\", like \"2026-12-15\"; not " + repr(date))
  }
  let d = datetime(year: int(parts.at(0)), month: int(parts.at(1)), day: int(parts.at(2)))
  if d == none { panic("exam.with(date: " + repr(date) + "): not a date") }
  d.display("[day padding:none] [month repr:long] [year]")
}

#let exam(course: "", title: "", short: "", date: none, course-code: "", term-code: "", exam-code: "",
          session: none,   // the course session, a whole number (optional): follows the course code in the exam identifier, CP1-2-F26-Q2
          id-label: sys.inputs.at("id-label", default: "ID"), instructions: auto, code-language: "python", body) = {
  check-document(body)
  if type(code-language) != str { panic("exam.with(code-language: ...) is the name of a language, e.g. \"python\" (\"txt\": no highlighting), not " + repr(code-language)) }
  if session != none and type(session) != int { panic("exam.with(session: ...) is a whole number, like 2; not " + repr(session)) }
  let shown-date = exam-date(date)
  // the big title: the course as written, or, with the user's "code in the title" setting (sys.inputs
  // code-in-title, "1"), "CP1 — Title" or "CP1-2 — Title" with a session (a course code and dash already at
  // the front of the course are cut off first)
  let big-title = course
  if sys.inputs.at("code-in-title", default: "0") == "1" and course-code != "" {
    let rest = if course.starts-with(course-code) {
      course.slice(course-code.len()).trim(regex("^\\s*[-–—:]?\\s*"), at: start)
    } else { course }
    let head = course-code + if session == none { "" } else { "-" + str(session) }
    big-title = if rest == "" { head } else { head + " — " + rest }
  }
  // the exam identifier: course, session (if there is one), term and exam codes: CP1-F26-Q2, CP1-2-F26-Q2
  let exam-id = (course-code,) + (if session == none { () } else { (str(session),) }) + (term-code, exam-code)
  exam-id = exam-id.join("-")
  set document(title: course + " – " + title)
  if not solutions {
    [#metadata((kind: "exam", course: course, title: title, short: short, exam-id: exam-id,
                id-label: id-label, margin-top: page-top.mm(), margin-bottom: page-bottom.mm())) <omr>]
  }
  set text(font: font, size: 11pt, fill: ink)
  set par(justify: true, leading: 0.7em, spacing: 1em)
  set page(paper: "a4", margin: (x: page-x, top: page-top, bottom: page-bottom), header-ascent: 3mm,
    header: context if here().page() > 1 {
      set text(size: 0.85em, fill: muted)
      short
      if solutions { h(1.5em); text(fill: solution-red, weight: "bold")[SOLUTIONS] } else {
        h(1.5em)
        [Name:]
        h(0.4em)
        box(width: 1fr, line(length: 100%, stroke: 0.4pt + muted))
      }
    },
    footer: context {
      let t = text(size: 0.85em, fill: muted, counter(page).display("1 / 1", both: true))
      let s = measure(t)
      align(center, box({ record("footer", s.width, s.height); t }))
    },
    footer-descent: 40%,
    foreground: if not solutions { page-marks(exam-id) })

  show heading.where(level: 1): it => block(above: 1.8em, below: 1em, width: 100%,
    stroke: (bottom: 0.8pt + accent.lighten(75%)), inset: (bottom: 3pt),
    text(size: 1.2em, fill: accent-text, weight: "bold", it.body))
  show heading.where(level: 2): it => block(above: 1.3em, below: 0.7em, sticky: true,
    text(size: 1.1em, fill: black, weight: "bold", it.body))
  show heading.where(level: 3): it => block(above: 1em, below: 0.6em, sticky: true,
    text(fill: black, weight: "bold", it.body))
  show raw.where(block: false): it => if it.at("label", default: none) == <omr-code> { it } else {
    box(fill: code-bg, outset: (x: 1.5pt, y: 2.5pt), radius: 2pt, it) }
  show raw.where(block: true): it => if it.at("label", default: none) == <omr-code> { it } else {
    block(width: 100%, fill: code-bg, inset: 6pt, radius: 2pt, it) }
  set raw(lang: if code-language in ("", "txt") { none } else { code-language })   // inline code and untagged blocks
  set enum(numbering: n => text(fill: accent-text, weight: "bold", size: 0.9em)[#n.])
  set table(stroke: none, fill: (_, y) => if y > 0 and calc.even(y) { row-alt })
  show table: it => context {   // #table-style sets the position, its borders replace the rules
    let look = table-look.get()
    align(look.position, if look.rules { block(stroke: (y: 0.8pt + ink), inset: (y: 2pt), it) } else { it })
  }

  block(width: 100%, fill: accent, inset: (x: 12pt, y: 10pt), radius: 3pt, text(fill: on-accent, {
    text(size: 0.85em, upper(if shown-date == none { title } else { title + " · " + shown-date }))
    linebreak()
    text(size: 1.6em, weight: "bold", big-title)
  }))
  if solutions { v(0.6em) } else {
    identification(id-label)
    // instructions: auto (the default rules), none, or own content
    instructions-box(if instructions == auto { default-instructions() } else { instructions })
  }
  body
}
