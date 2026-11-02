// @TITLE@ – @CODE@ @COURSE@ (@TERM@)
// Created by `omr init` (or Initialize in the exam generation app) from the omr
// package's template: replace the example questions. build/omr.typ (the style)
// was copied into this folder, so it builds on its own: Build in the generation
// app. README.md has the steps from here to the grades.
//
// Rules: every question is a #question-block holding sub-questions, one function per type
// (#multiple-choice, #fill-gaps, #open-question, #drawing), each with its own points
// (error-budget:, weight:); every answer space comes from them.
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
  #multiple-choice(weight: 2)[Which of the following is not a Python data type?][
    - `int`
    - `float`
    - #correct[`num`]
    - `str`
  ][
    `num` is not a type; `int` and `float` are.
  ]
]

// Multiple choice, several answers: two or more #correct make it "mark all that apply"
// (square boxes); error-budget: the errors before it scores 0 (default: the right options)
#question-block(title: "Mark all that apply")[
  #multiple-choice(error-budget: 2, weight: 3)[Which of these values are `True` when converted with `bool()`?][
    - #correct[`1`]
    - `0`
    - #correct[`"False"`]
    - `""`
    - #correct[`[0]`]
    - `None`
  ]
]

// Fill the gaps: a #blank[answer] per gap, one point each; a list of expressions (the gap that
// ends an item runs on to the end of the line), or a text (each gap as long as its answer); in a
// code block a gap is <<answer>> (gap-delimiters: ("[[", "]]") for code that uses << or >>)
#question-block(title: "Fill the gaps")[
  #fill-gaps(weight: 3)[Write the value of each expression.
    + `7 // 2` #blank[`3`]
    + `"ab" * 2` #blank[`"abab"`]
    + `len([1, 2, 3])` #blank[`3`]
  ]
  #fill-gaps(weight: 2)[Traceback is the name of #blank[error] #blank[messages] in Python. It contains useful information such as the #blank[name] of the file, the #blank[line] number and a comment.]
  #fill-gaps[Complete the function so that it returns the sum of the list.
    ```python
    def total(nums):
        result = <<0>>
        for n in nums:
            result <<+=>> n
        return result
    ```
  ]
]

// A question of several sub-questions, lettered a), b)...: an intro, then each sub-question
// with its own points; free text may stand between them
#question-block(title: "Lists")[
  Consider the list `nums = [10, 20, 30]`.

  #fill-gaps(weight: 2)[A list that can't be changed after it is created is called #blank[immutable], and Python's immutable sequence is the #blank[tuple]. ]
  #open-question(weight: 2, lines: 1)[What does `nums[-1]` return?][`30`, the last element.]
  #multiple-choice[Which call adds `40` at the end of `nums`?][
    - `nums.add(40)`
    - #correct[`nums.append(40)`]
    - `nums.insert(40)`
  ]
]

= Problems

// Open question: ruled lines (lines:, default 2), the model answer in the solutions PDF
#question-block(title: "Open question")[
  #open-question(error-budget: 4, weight: 6, lines: 4)[
    Explain the difference between a `for` loop and a `while` loop, and say when you would use each.
  ][
    A `for` loop runs once for each element of a sequence, so the number of iterations is known
    in advance; a `while` loop repeats as long as a condition is true. Use `for` to go through a
    list or a range, `while` when the end depends on a condition.
  ]
]

// Open question with a code answer: the model answer a code block; ruled: false gives the same
// room without lines
#question-block(title: "Function definition")[
  #open-question(error-budget: 4, weight: 10, lines: 6, ruled: false)[
    Define a function `double(x)` that returns twice its argument.
  ][
    ```python
    def double(x):
        return 2 * x
    ```
  ]
]

// Drawing: a frame without lines, height: high (at most one page); the solution in its place
// in the solutions PDF (text, or an #image(...): the model comments from the text only)
#question-block(title: "Drawing")[
  #drawing(error-budget: 3, weight: 6, height: 7cm)[
    Draw the flow chart of a program that reads a number `n` and prints whether it is even or odd.
  ][
    Start → read `n` → decision `n % 2 == 0`: yes → print "even", no → print "odd" → end.
  ]
]

// Essay: pages: full answer pages after the question (only when the sub-question is alone in
// its #question-block); the model answer in the solutions PDF
#question-block(title: "Essay")[
  #open-question(error-budget: 8, weight: 10, pages: 1)[
    Write a program that reads numbers until the user types 0, then prints how many were read,
    their sum and their average. Explain the choices you made.
  ][
    A `while` loop reads the numbers and stops at 0, keeping a count and a running sum; the
    average is the sum divided by the count, checked to be nonzero.
  ]
]
