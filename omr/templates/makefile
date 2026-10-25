# Build the exam @TEX@ (written by omr init):
#   make            student PDF + layout file (build/@STEM@.omr.csv) + answer key,
#                   then remove the LaTeX auxiliary files
#   make exam       student PDF + layout file only
#   make solutions  answer key only (@STEM@_solutions.pdf)
#   make clean      remove the LaTeX auxiliary files
# Needs latexmk (MiKTeX or TeX Live). Rebuild after every change to the exam.
# latexmk runs here, at the root: the PDFs are written next to the source, the auxiliary
# files and the layout file in build/ (where the style is found: build/latex/heading_modern.tex).
# No shell commands, so it works from cmd or PowerShell on Windows too.
EXAM := @STEM@
BUILD := build
STYLE := $(BUILD)/latex/heading_modern.tex
LATEXMK := latexmk -pdf -interaction=nonstopmode -auxdir=$(BUILD) -outdir=.

all: exam solutions clean

exam: $(EXAM).pdf

solutions: $(EXAM)_solutions.pdf

$(EXAM).pdf: $(EXAM).tex $(STYLE)
	$(LATEXMK) $(EXAM).tex

# answer key: the same source with \showSolutions set to 1
$(EXAM)_solutions.pdf: $(EXAM).tex $(STYLE)
	$(LATEXMK) -jobname=$(EXAM)_solutions "-usepretex=\def\showSolutions{1}" $(EXAM).tex

clean:
	latexmk -c -auxdir=$(BUILD) -outdir=. $(EXAM).tex
	latexmk -c -auxdir=$(BUILD) -outdir=. -jobname=$(EXAM)_solutions $(EXAM).tex

.PHONY: all exam solutions clean
