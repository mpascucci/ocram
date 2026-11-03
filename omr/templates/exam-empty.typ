// @TITLE@ – @CODE@ @COURSE@ (@TERM@)
// Created by `omr init` (or Initialize in the exam generation app) from the omr
// package's template: add your questions (Add question in the Exam editor). build/omr.typ (the style)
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

= Questions
