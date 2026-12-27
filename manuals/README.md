# The manuals

Eight technical manuals of the US Army for air conditioners and heaters, 2,452 pages. They were written for the US government and are marked "Approved for public release; distribution is unlimited". Work of the US government has no copyright in the United States (17 USC 105). They stand in for the makers' manuals, which a real company would need the right to use.

- `list.csv`: which manuals, and the units they are about
- `fetch.py`: gets the PDF files from liberatedmanuals.com into `pdf/`, which is not part of this repository
- `read.py`: turns them into `pages/`, one line for each page with its text and where the text stands
- `checksums.txt`: shows whether a PDF is the one that was read

`pages/` is in the repository, so `fetch.py` is only needed to show the pictures of the pages, and `read.py` only to read them again. `read.py` needs Tesseract 5.
