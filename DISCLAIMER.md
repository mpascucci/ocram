# Disclaimer

## How OCRAM was made: AI disclosure

OCRAM was written with an AI coding assistant, Claude Code (Anthropic), using the Claude models available between October and November 2026. The author directed the work throughout:

- **The author** decided what OCRAM does and how: the exam layout, the reading of the scans, the grading workflow, the data handling, the user interface. These decisions are recorded in the design notes, kept in the repository at the tag [`development-history`](https://github.com/mpascucci/ocram/tree/development-history/plan). The author reviewed the results, and tested the software on real printed exams, real scans and real grading sessions.
- **The assistant** wrote most of the code, the tests and the documentation, from the author's instructions, and proposed options that the author accepted, changed or rejected.

The assistant was used to develop OCRAM only. OCRAM itself sends nothing to it: the language models that OCRAM uses while grading are separate and run on your computer (see below and [Student data](docs/student-data.md)).

## You are responsible for the grades

OCRAM helps you grade; it does not grade for you. Everything it proposes can be wrong and must be checked:

- **multiple choice**: a bubble can be misread (a light mark, an erased answer, a stray line, a poor scan);
- **identification**: the student proposed for a copy, from the handwritten name and identifier, can be the wrong one;
- **transcriptions and suggested comments**: the local models can misread handwriting, correct a student's mistake while transcribing it, or suggest a comment that does not fit the answer;
- **scans**: a page can be missing, duplicated, unreadable or filed under the wrong copy.

OCRAM shows its uncertain readings as warnings and flags, and asks you to confirm identifications, but it cannot catch every error. The grades it exports are yours: check them before you publish them or send them to the students.

## You are responsible for the student data

Scans, class lists, results, exports and snapshots contain personal data about your students. OCRAM keeps them in the exam's working folder on your computer and sends nothing anywhere, but where that folder lives, who can open it, how it is backed up and when it is deleted are up to you:

- keep working folders and archives (the snapshot zip and the scans) in safe storage: your own disk, protected by your account's password and, preferably, disk encryption; not in cloud-synced or shared folders unless your institution approves them for this data;
- send each student only their own results (annotated PDFs, HTML pages, passwords), and keep the password list to yourself;
- pair tablets only on a trusted network (the connection is plain HTTP), or run the app with `--local-only`;
- follow your institution's rules on student data: who may access it, how long it is kept, how it is deleted.

Details: [Student data](docs/student-data.md).

## No warranty

OCRAM is provided as is, without any warranty, as stated in the [licence](LICENSE) (GNU Affero General Public License, version 3 or later, sections 15 and 16).
