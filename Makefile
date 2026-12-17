# Build the resume PDF and regenerate README.md from main.tex.
#
#   make          build the PDF and README.md
#   make pdf      build build/Salman_Jaher_Resume.pdf only
#   make readme   regenerate README.md only
#   make open     build and open the PDF
#   make watch    live preview in the browser, rebuilding on every save
#   make site     assemble the GitHub Pages site in build/site (used by CI)
#   make clean    delete build output

TEX       := main.tex
NAME      := Salman_Jaher_Resume
BUILD     := build
PDF       := $(BUILD)/$(NAME).pdf
LOG       := $(BUILD)/$(TEX:.tex=.log)
PAGES_URL ?= https://salmanjaher.github.io/resume

# Never leave a half-written target behind if a recipe fails.
.DELETE_ON_ERROR:
.PHONY: all pdf readme open watch site clean

all: pdf readme

pdf: $(PDF)

$(PDF): $(TEX)
	@mkdir -p $(BUILD)
	tectonic --keep-logs --outdir $(BUILD) $(TEX)
	@if grep -q 'Missing character' $(LOG); then \
	  grep 'Missing character' $(LOG); \
	  echo "error: the font is missing glyphs used in $(TEX) (see $(LOG))"; \
	  exit 1; \
	fi
	mv $(BUILD)/$(TEX:.tex=.pdf) $@

readme: README.md

README.md: $(TEX) scripts/tex2md.py
	python3 scripts/tex2md.py $(TEX) --pdf-url $(PAGES_URL)/$(NAME).pdf > $@.tmp \
	  || { rm -f $@.tmp; exit 1; }
	mv $@.tmp $@

open: pdf
	open $(PDF)

watch:
	python3 scripts/preview.py --pdf $(PDF)

site: pdf
	@mkdir -p $(BUILD)/site
	cp $(PDF) $(BUILD)/site/
	cp pages/index.html $(BUILD)/site/index.html

clean:
	rm -rf $(BUILD) README.md.tmp
