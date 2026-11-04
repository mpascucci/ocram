// @TITLE@ – @CODE@ @COURSE@ (@TERM@)
// Created by `omr init` (or Initialize in the exam generation app) from the omr
// package's template: replace the example questions. build/omr.typ (the style)
// was copied into this folder, so it builds on its own: Build in the generation
// app. README.md has the steps from here to the grades.
//
// Rules: every question is a #question-block holding sub-questions, one function per type
// (#multiple-choice, #fill-gaps, #open-question, #drawing), each with its own points
// (error-budget:, weight:); every answer space comes from them. The questions below are easy
// on purpose: they show what each kind of question and each way of writing can do.
#import "build/omr.typ": *

#show: exam.with(
  course: "@CODE@ – @COURSE@",
  title: "@TITLE@ · @TERM@",
  short: "@SHORT@",                // running header text
  // date: "2026-12-15",           // the exam's date, printed after the title (optional)
  // the exam identifier in the page QR codes, <course>-<term>-<exam>:
  // capitals and digits only (the QR code stays small)
  course-code: "@CODE@",
  term-code: "@TERMCODE@",
  exam-code: "@EXAMCODE@",
  // the instructions box on page 1: auto (pen, multiple choice, answer spaces, QR codes,
  // every page), none, your own [...], or more rules: default-instructions[Calculators allowed.]
  instructions: auto,
)

= Theory questions

// Multiple choice, one answer: one #correct (filled in the solutions PDF); the third block, a
// comment shown in the solutions PDF only, is optional
#question-block(title: "Multiple choice")[
  #multiple-choice(weight: 2)[What is the capital of Australia?][
    - Sydney
    - Melbourne
    - #correct[Canberra]
    - Perth
  ][
    Canberra was built as a compromise between Sydney and Melbourne.
  ]
]

// Multiple choice, several answers: two or more #correct make it "mark all that apply"
// (square boxes); error-budget: the errors before it scores 0 (default: the right options)
#question-block(title: "Mark all that apply")[
  #multiple-choice(error-budget: 2, weight: 3)[Which of these animals are *mammals*?][
    - #correct[Dolphin]
    - Shark
    - #correct[Bat]
    - Eagle
    - #correct[Whale]
    - Frog
  ]
]

// Fill the gaps: a #blank[answer] per gap, one point each; a list of expressions (the gap that
// ends an item runs on to the end of the line, math between $ $), or a text (each gap as long as
// its answer); in a code block a gap is <<answer>> (gap-delimiters: ("[[", "]]") for code that
// uses << or >>)
#question-block(title: "Fill the gaps")[
  #fill-gaps(weight: 3)[Write the result of each operation.
    + $7 times 6 =$ #blank[42]
    + $100 / 4 =$ #blank[25]
    + $2^5 =$ #blank[32]
  ]
  #fill-gaps(weight: 2)[Water is made of #blank[hydrogen] and #blank[oxygen]. At sea level it boils at #blank[100] degrees Celsius and freezes at #blank[0] degrees.]
  #fill-gaps[Complete the loop so that it prints `hello` three times.
    ```python
    for i in range(<<3>>):
        print(<<"hello">>)
    ```
  ]
]

// A question of several sub-questions, lettered a), b)...: an intro (here a text, a table and an
// image, each its own box in the editor), then each sub-question with its own points; free text
// may stand between them
#question-block(title: "Several parts")[
  The table and the picture show the planets Earth, Mars and Jupiter.
  // --- (box delimiter, added by editor) ---
  #table-style(caption: [Three planets])[
  #table(columns: 2,
    table.header([*Planet*], [*Diameter (km)*]),
    [Earth], [12 742],
    [Mars], [6 779],
    [Jupiter], [139 820],
  )
  ]
  // --- (box delimiter, added by editor) ---
  #image-style(caption: [Mars, seen by the Viking orbiters (NASA, public domain)])[#image("images/mars.jpg", width: 30%)]

  #fill-gaps(weight: 2)[The largest planet in the table is #blank[Jupiter] and the smallest is #blank[Mars].]
  #open-question(weight: 2, lines: 1)[Which planet is closer to the Sun, Earth or Mars?][Earth.]
  #multiple-choice[Which planet is known as the red planet?][
    - Earth
    - #correct[Mars]
    - Jupiter
  ]
]

= Problems

// Open questions: ruled lines (lines:, default 2), the model answer in the solutions PDF; the second
// one is answered on a separate sheet
#question-block(title: "Open question")[
  #open-question(error-budget: 4, weight: 6, lines: 4)[
    Explain why we have *seasons* on Earth, and say what role the _tilt_ of the axis plays.
  ][
    The Earth's axis is tilted. During the year, each hemisphere leans towards the Sun for
    some months (summer: more direct light, longer days) and away from it for others (winter).
  ]
  // answered on a separate sheet: separate-sheet: true leaves out the answer space (a one-line note
  // is printed instead) and the scanner doesn't read it: it is graded by hand, with the manual score
  #open-question(error-budget: 4, weight: 4, separate-sheet: true)[
    Describe your favourite season and say why you like it.
  ][
    Any clear answer with at least one reason.
  ]
]

// Open question with a code answer: the model answer a code block; ruled: false gives the same
// room without lines
#question-block(title: "Function definition")[
  #open-question(error-budget: 4, weight: 10, lines: 6, ruled: false)[
    Write a Python function `to_fahrenheit(c)` that converts a temperature from Celsius to
    Fahrenheit: $F = C times 9 / 5 + 32$.
  ][
    ```python
    def to_fahrenheit(c):
        return c * 9 / 5 + 32
    ```
  ]
]

// Drawing: a frame without lines, height: high (at most one page; grid: true, a thin square
// grid inside); the solution in its place in the solutions PDF (text, or an #image(...): the
// model comments from the text only)
#question-block(title: "Drawing")[
  #drawing(error-budget: 3, weight: 6, height: 7cm, grid: true)[
    Draw a plant cell and label the cell wall, the nucleus and the chloroplasts.
  ][
    A rectangle (the cell wall) with the nucleus in the middle and several small ovals
    (the chloroplasts) near the wall, each part labelled.
  ]
]

// Essay: pages: full answer pages after the question (only when the sub-question is alone in
// its #question-block); the model answer in the solutions PDF
#question-block(title: "Essay")[
  #open-question(error-budget: 8, weight: 10, pages: 1)[
    Write a short text about a place you would like to visit, and say why.
  ][
    Any clear text: an introduction naming the place, two or three reasons, and a conclusion.
  ]
]
