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
// typst.query and writes the layout file; questions and parts record their text
// and solutions too (the items file). The solutions PDF records nothing.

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
// question number -> how many parts it has (written at its end; read with .final())
#let parts-count = state("omr-parts", (:))

// Whether the current part is its question's only one: then it has no letter (in the PDF and
// in the records: the item is the question's, "Q3", not "Q3a")
#let alone-part() = parts-count.final().at(str(question-counter.get().first()), default: 0) == 1

// The current question and part ("" outside a part, or in a question's only part), as text
#let current-item() = {
  let q = question-counter.get().first()
  let p = part-counter.get().first()
  (question: if q > 0 { str(q) } else { "" },
   part: if in-part.get() and p > 0 and not alone-part() { numbering("a", p) } else { "" },
   in-part: in-part.get())   // also in an only part (no letter): the build checks what is outside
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

// The grading of the current question or part; prints nothing
#let grading(max, weight, bonus) = if not solutions {
  assert(type(max) in (int, float) and type(weight) in (int, float),
    message: "max and weight must both be given, as numbers")
  context [#metadata((kind: "grading", max: max, weight: weight, bonus: bonus, ..current-item())) <omr>]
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

#let text-mark(text: "", solution: none, sketch: false) = metadata((omr-text: text, omr-solution: solution,
  omr-sketch: sketch))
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
  if c.has("children") { return c.children.map(plain).join() }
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

// ---- Answer space -------------------------------------------------------------
#let line-gap = 9mm   // between answer lines
#let page-top = 32mm      // margins of the exam pages (#exam): a sketch fits between them
#let page-bottom = 30mm

#let solution-block(body) = block(width: 100%, inset: (left: 8pt, y: 4pt),
  stroke: (left: 2pt + solution-red), fill: solution-red.lighten(95%),
  text(fill: solution-red, body))

// `lines` ruled lines in a gray frame, its bottom edge the last one
#let ruled(width, lines) = block(breakable: false, width: 100%, height: lines * line-gap,
    stroke: 0.5pt + box-gray, {
  record("answer-area", width, lines * line-gap)
  for k in range(1, lines) {
    place(top + left, dy: k * line-gap, line(length: 100%, stroke: 0.5pt + rule-gray))
  }
})

// Ruled lines, or the solution in their place:
// #answer(lines: 3)[The solution.]; code: #answer(lines: 6)[```python ...```]
#let answer(lines: 3, body) = {
  text-mark(text: "\n" + area-mark + "\n", solution: plain(body).trim())
  visual(if solutions { solution-block(body) } else { layout(size => ruled(size.width, lines)) })
}

// A blank from just after the text to the end of the line (`width: 5cm`: that long), or
// the solution in its place: #blank[42]
#let blank(width: auto, body) = {
  text-mark(text: " " + area-mark, solution: plain(body).trim())
  let width = if width == auto { 1fr } else { width }
  visual({
    h(0.8em)
    if solutions { box(width: width, text(fill: solution-red, body)) } else {
      box(width: width, height: 7.5mm, baseline: 1.5mm, {
        layout(size => record("answer-area", size.width, 7.5mm))
        place(bottom + left, dy: -1.5mm + 0.7mm, line(length: 100%, stroke: 0.5pt + rule-gray))
      })
    }
  })
}

// The top of each question and part block, for a sketch to measure what comes before it in
// its block. In a `place`, exactly where it is in the flow (plain metadata goes with the next
// element).
#let block-start = place([#metadata(none) <omr-start>])

// A frame without lines, to draw in (a flow chart, a diagram), `height` high; at most what
// fits on one page below the start of its question or part (a question never splits; what
// follows the sketch is not counted: omr build warns if it runs past the bottom margin).
// In the solutions PDF, the solution: #sketch(height: 6cm)[The expected drawing.]
#let sketch(height: 6cm, body) = {
  text-mark(text: "\n" + area-mark + "\n", solution: plain(body).trim(), sketch: true)
  visual(if solutions { solution-block(body) } else {
    layout(size => context {
      let pos = here().position()
      // from the top of the block to the sketch (on the same page: the block never splits)
      let starts = query(selector(<omr-start>).before(here()))
      let before = if starts.len() > 0 and starts.last().location().position().page == pos.page {
        pos.y - starts.last().location().position().y
      } else { 0pt }
      let page-body = page.height - page-top - page-bottom
      let h = calc.max(calc.min(height.to-absolute(), page-body - before - 1mm), 0pt)
      block(breakable: false, width: 100%, height: h, stroke: 0.5pt + box-gray,
        record("answer-area", size.width, h, label: "sketch"))
    })
  })
}

// Full answer pages after a long question (#long-question): ruled lines, or (lines: false)
// an empty frame, a sketch area (not transcribed); not in the solutions PDF
#let full-pages(n, lines) = if not solutions and n > 0 {
  for i in range(n) {
    pagebreak(weak: true)
    context text(fill: accent-text, weight: "bold")[Answer page – Question #current-item().question]
    // at the top of a page: the page body less the title line
    layout(size => if lines {
      ruled(size.width, calc.floor((size.height - 2em).to-absolute() / line-gap))
    } else {
      let h = (size.height - 2em).to-absolute()
      block(breakable: false, width: 100%, height: h, stroke: 0.5pt + box-gray,
        record("answer-area", size.width, h, label: "sketch"))
    })
  }
  pagebreak(weak: true)
}

// A note shown after the item in the solutions PDF only: #note[num is not a type.]
#let note(body) = {
  text-mark(solution: plain(body).trim())
  if solutions { visual(text(fill: solution-red, size: 0.9em, body)) }
}

// ---- Multiple choice ------------------------------------------------------------
// #choices([`int`], [`float`], correct[`num`], [`str`]): one answer, round bubbles
// #checkboxes(correct[`1`], [`0`], ...): mark all that apply, square boxes
#let correct(body) = (omr-correct: body)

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

// The text-mark of the options (the list, the correct ones), then each option drawn
#let options(kind, items) = {
  let opts = items.enumerate().map(((i, it)) => {
    let ok = type(it) == dictionary
    (numbering("A", i + 1), if ok { it.omr-correct } else { it }, ok)
  })
  let listed = opts.map(((l, b, _)) => "(" + l + ") " + plain(b).trim()).join("\n")
  let right = opts.filter(o => o.at(2)).map(((l, b, _)) => l + " (" + plain(b).trim() + ")")
  let mark = text-mark(text: "\n" + (if kind == "multichoice" { "(mark all that apply)\n" } else { "" })
    + listed + "\n", solution: "Correct: " + right.join(", "))
  return (mark, ..opts.map(((l, b, ok)) => box(bubble(kind, l, ok) + h(0.5em) + b)))
}

#let choices(inline: true, ..items) = {
  let (mark, ..opts) = options("choice", items.pos())
  mark
  visual(if inline { block(opts.join(h(1.6em))) } else { block(stack(spacing: 0.8em, ..opts)) })
}

#let checkboxes(columns: 2, ..items) = {
  let (mark, ..opts) = options("multichoice", items.pos())
  mark
  visual(block(grid(columns: (1fr,) * columns, row-gutter: 0.8em, ..opts)))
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

// ---- Questions and parts -----------------------------------------------------
#let bonus-tag = box(fill: accent.lighten(88%), inset: (x: 3pt, y: 2pt), radius: 1.5pt,
  text(fill: accent-text, size: 0.7em, weight: "bold")[BONUS])

// The text and solutions of a question or part, for the items file
#let item-record(title, body) = if not solutions {
  let text = plain(body).replace(regex("[ \t]+"), " ").replace(regex(" *\n *"), "\n")
    .replace(regex("\n{3,}"), "\n\n").trim()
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

// The block of a question: the Qn box, the title, the grading, the body
#let question-block(title, max, weight, bonus, body) = {
  let graded = max != none or weight != none
  visual(block(above: 1.6em, breakable: not graded, {
    block-start
    block(sticky: true, below: 0.8em, {
      // the box from the ascender to the descender: the tail of the Q inside it
      context box(fill: accent, inset: (x: 3pt, y: 1.5pt), radius: 1.5pt,
        text(fill: on-accent, weight: "bold", size: 0.85em, top-edge: "ascender", bottom-edge: "descender")[Q#question-counter.get().first()])
      h(0.5em)
      strong(title)
      if bonus { h(0.5em); bonus-tag }
    })
    if graded { grading(max, weight, bonus) }
    body
  }))
}

// #question("Title", max: 4, weight: 10)[text and answer space]
// A question with parts has no max/weight: each part has its own. A question's only part has
// no letter: the question looks like a single one, its points on the part (the exam editor's way).
// A graded question never splits across pages: it moves to the next page whole,
// with its answer space. A question with parts splits between parts.
// skip: true leaves the question out of both PDFs (not numbered, nothing recorded).
#let question(title, max: none, weight: none, bonus: false, skip: false, body) = {
  if skip { return }
  question-counter.step()
  part-counter.update(0)
  item-record(title, body)
  question-block(title, max, weight, bonus, body)
  context {
    let (q, n) = (str(question-counter.get().first()), part-counter.get().first())
    parts-count.update(d => { d.insert(q, n); d })
  }
}

// A question answered on full pages after it (a long proof, an essay):
// #long-question("Title", max: 8, weight: 10, pages: 2, lines: true)[question text][model answer]
// lines: false gives empty pages (a drawing: not transcribed). The model answer in the
// solutions PDF, below the text (no answer pages there).
#let long-question(title, max: none, weight: none, bonus: false, skip: false, pages: 1, lines: true, ..blocks) = {
  if skip { return }
  let (body, solution) = if blocks.pos().len() > 1 { blocks.pos() } else { (blocks.pos().first(), none) }
  assert(max != none and weight != none, message: "a long question needs max and weight")
  assert(type(pages) == int and pages > 0, message: "pages: a whole number of answer pages, at least 1")
  question-counter.step()
  part-counter.update(0)
  let answer = plain(solution).trim()
  // the answer pages are the question's answer areas, the model answer with the first
  item-record(title, body + range(pages).map(i => text-mark(text: "\n" + area-mark + "\n",
    solution: if i == 0 { answer } else { "(continued)" }, sketch: not lines)).join())
  question-block(title, max, weight, bonus, body + if solutions and solution != none { solution-block(solution) })
  full-pages(pages, lines)
}

// #part(max: 1, weight: 2)[text and answer space], inside a question; never split
#let part(max: none, weight: none, bonus: false, body) = {
  part-counter.step()
  in-part.update(true)
  item-record("", body)
  let content = {
    if bonus { bonus-tag; h(0.4em) }
    if max != none or weight != none { grading(max, weight, bonus) }
    body
  }
  // a question's only part: no letter (the question's own text and answer, its points on the part)
  visual(block(above: 1.1em, breakable: false, block-start + context if alone-part() { content } else {
    grid(columns: (auto, 1fr), column-gutter: 0.5em,
      text(fill: accent-text, weight: "bold", numbering("a)", part-counter.get().first())), content)
  }))
  in-part.update(false)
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
  id-boxes("firstname", 20), id-boxes("lastname", 20))

// The line for the student identifier, after its label, to the end of the line
#let identifier-line(label) = block(width: 100%, {
  small-label(label)
  h(0.5em)
  // the writing room above the line, and 1.5 mm below it
  box(width: 1fr, height: 9.5mm, baseline: 1.5mm, {
    layout(size => record("identifier", size.width, 9.5mm))
    place(bottom + left, dy: -1.5mm, line(length: 100%, stroke: 0.5pt + box-gray))
  })
})

#let identification(id-label) = {
  block(width: 100%, fill: accent.lighten(90%), inset: (x: 6pt, y: 5pt), radius: 2pt,
    align(center, text(fill: accent-text, weight: "bold")[Write in CAPITAL LETTERS: one letter per box, starting from the left.]))
  name-boxes()
  v(2mm)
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

#let name-date-lines() = block(above: 1em, below: 1.2em, {
  small-label[Name]; h(0.5em); box(width: 48%, line(length: 100%, stroke: 0.5pt + ink))
  h(1fr)
  small-label[Date]; h(0.5em); box(width: 20%, line(length: 100%, stroke: 0.5pt + ink))
})

// ---- The document -------------------------------------------------------------
#let exam(course: "", title: "", short: "", course-code: "", term-code: "", exam-code: "",
          id-label: sys.inputs.at("id-label", default: "ID"), instructions: auto, body) = {
  let exam-id = (course-code, term-code, exam-code).join("-")
  set document(title: course + " – " + title)
  if not solutions {
    [#metadata((kind: "exam", course: course, title: title, short: short, exam-id: exam-id,
                id-label: id-label, margin-bottom: page-bottom.mm())) <omr>]
  }
  set text(font: font, size: 11pt, fill: ink)
  set par(justify: true, leading: 0.7em, spacing: 1em)
  set page(paper: "a4", margin: (x: 23mm, top: page-top, bottom: page-bottom), header-ascent: 6mm,
    header: context if here().page() > 1 {
      set text(size: 0.85em, fill: muted)
      short
      if solutions { h(1.5em); text(fill: solution-red, weight: "bold")[SOLUTIONS] }
      h(1.5em)
      [Name:]
      h(0.4em)
      box(width: 1fr, line(length: 100%, stroke: 0.4pt + muted))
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
  show raw.where(block: false): it => box(fill: code-bg, outset: (x: 1.5pt, y: 2.5pt), radius: 2pt, it)
  show raw.where(block: true): it => block(width: 100%, fill: code-bg, inset: 6pt, radius: 2pt, it)
  set raw(lang: "python")
  set enum(numbering: n => text(fill: accent-text, weight: "bold", size: 0.9em)[#n.])
  set table(stroke: none, fill: (_, y) => if y > 0 and calc.even(y) { row-alt })
  show table: it => align(center, block(stroke: (y: 0.8pt + ink), inset: (y: 2pt), it))

  block(width: 100%, fill: accent, inset: (x: 12pt, y: 10pt), radius: 3pt, text(fill: on-accent, {
    text(size: 0.85em, upper(title))
    linebreak()
    text(size: 1.6em, weight: "bold", course)
  }))
  if solutions { name-date-lines() } else {
    identification(id-label)
    // instructions: auto (the default rules), none, or own content
    instructions-box(if instructions == auto { default-instructions() } else { instructions })
  }
  body
}
