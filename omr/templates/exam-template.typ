// @TITLE@ – @CODE@ @COURSE@ (@TERM@)
// Created by `omr init` (or Initialize in the exam generation app) from the omr
// package's template: replace the example questions. build/omr.typ (the style)
// was copied into this folder, so it builds on its own: Build in the generation
// app. README.md has the steps from here to the grades.
//
// Rules: every answer space is an #answer, a #blank, a #sketch or a multiple choice; every
// graded question or part has max and weight; a question with parts has all its
// answer space and grading inside the parts.
#import "build/omr.typ": *

#show: exam.with(
  course: "@CODE@ – @COURSE@",
  title: "@TITLE@ · @TERM@",
  short: "@SHORT@",                // running header text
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

// Multiple choice, one answer (the correct one is filled in the solutions PDF)
#question("Multiple choice", max: 1, weight: 2)[
  Which of the following is not a Python data type? Mark one.
  #choices([`int`], [`float`], correct[`num`], [`str`])
  #note[num is not a type; int and float are.]
]

// Multiple choice, several answers ("mark all that apply": square boxes)
#question("Mark all that apply", max: 2, weight: 3)[
  Which of these values are `True` when converted with `bool()`?
  #checkboxes(correct[`1`], [`0`], correct[`"False"`], [`""`], correct[`[0]`], [`None`])
]

// Several short blanks: one per line, graded together
#question("Short answers", max: 3, weight: 3)[
  Write the value of each expression.
  + `7 // 2` #blank[`3`]
  + `"ab" * 2` #blank[`"abab"`]
  + `len([1, 2, 3])` #blank[`3`]
]

// A question with parts: each part graded on its own
#question("Question with parts")[
  Consider the list `nums = [10, 20, 30]`.
  #part(max: 1, weight: 2)[
    What does `nums[-1]` return?
    #answer(lines: 1)[`30`, the last element.]
  ]
  #part(max: 1, weight: 2)[
    How is a tuple different from a list?
    #answer(lines: 2)[A tuple is immutable: it cannot be changed after it is created.]
  ]
]

= Problems

// Open question: a few ruled lines, the model answer in the solutions PDF
#question("Open question", max: 4, weight: 6)[
  Explain the difference between a `for` loop and a `while` loop, and say when you would use each.
  #answer(lines: 4)[A `for` loop runs once for each element of a sequence, so the number of
  iterations is known in advance; a `while` loop repeats as long as a condition is true. Use
  `for` to go through a list or a range, `while` when the end depends on a condition.]
]

// Open question: the model answer as a code block (ruled lines for the student, the code
// in the solutions PDF)
#question("Function definition", max: 4, weight: 10)[
  Define a function `double(x)` that returns twice its argument.
  #answer(lines: 6)[
    ```python
    def double(x):
        return 2 * x
    ```
  ]
]

// Drawing: a frame without lines, this high (at most one page); the solution in its place in
// the solutions PDF (text, or an #image(...): the model comments from the text only)
#question("Drawing", max: 3, weight: 6)[
  Draw the flow chart of a program that reads a number `n` and prints whether it is even or odd.
  #sketch(height: 7cm)[Start → read `n` → decision `n % 2 == 0`: yes → print "even", no →
  print "odd" → end.]
]

// Essay: full answer pages after the question, ruled (or empty: lines: false)
// pages: how many; the model answer in the second brackets, shown in the solutions PDF
#long-question("Essay", max: 8, weight: 10, pages: 1, lines: true)[
  Write a program that reads numbers until the user types 0, then prints how many were read,
  their sum and their average. Explain the choices you made.
][
  A `while` loop reads the numbers and stops at 0, keeping a count and a running sum; the
  average is the sum divided by the count, checked to be nonzero.
]
