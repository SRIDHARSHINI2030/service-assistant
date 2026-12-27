# The manuals

Eight technical manuals of the US Army for air conditioners and heaters, 2,452 pages. They were written for the US government and are marked "Approved for public release; distribution is unlimited". Work of the US government has no copyright in the United States (17 USC 105). They stand in for the makers' manuals, which a real company would need the right to use.

- `list.csv`: which manuals, and the units they are about
- `fetch.py`: gets the PDF files from liberatedmanuals.com into `pdf/`, which is not part of this repository
- `read.py`: turns them into `pages/`, one line for each page with its text and where the text stands
- `checksums.txt`: shows whether a PDF is the one that was read

`pages/` is in the repository, so `fetch.py` is only needed to show the pictures of the pages, and `read.py` only to read them again. `read.py` needs Tesseract 5.

## Adding a manual

1. Put the PDF file into `pdf/`. Its name is the number of the manual with `-` instead of spaces.
2. Add a line to `list.csv`. `short` is a name for the address, `names` is what a question may call the unit, such as "9,000 BTU; F9000H".
3. Read it: `python manuals/read.py ac-9000` with the new short name. It prints how many warnings it found. Compare that number and a few tables with the PDF, because reading makes mistakes, above all in pictures.
4. `python -m manuals.vectors`, then `python -m manuals.load`. The new manual is used at once, for units that are already known within five minutes.
5. Write a few questions with their right answers for it before anybody relies on it, and ask them.

A manual of a maker is protected by copyright. The company needs the right to use it.
