# The 150 questions

Written on 27 December 2026 from the manuals and the made-up past jobs, before any part of the assistant existed. The history of this folder shows that.

`open.csv` has 50 questions. They are used while the assistant is being adjusted.
`closed.csv` has 100. They are run once, when everything else is finished, and the result is reported as it comes out.

| | open | closed |
|---|---|---|
| Answer in a manual | 35 | 70 |
| Answer in a past job of the technician's own branch | 5 | 10 |
| No answer | 10 | 20 |

| Column | Meaning |
|---|---|
| kind | `manual`, `job` or `none` |
| branch | whose technician asks. Empty means that it does not matter |
| about | the manual, by its short name in `manuals/list.csv` |
| answer | what a good answer says |
| facts | what must appear in it. Parts are separated by `;`, and `or` separates different ways to write the same thing |
| source | the pages that hold the answer, or the past job in `jobs/special.csv` |
| why | for questions without an answer, the reason |

A question counts as handled right when the answer has all facts, contradicts none of them and names a right page or job. For kind `none` it is right to say that the answer is not known.

Two manuals contradict themselves. TM 9-4120-398-14 gives 10 pounds of refrigerant on page 1-6 and 11.0 pounds on page 5-21. TM 9-4120-400-14 gives 20 amperes on page 1-7 and 19.4 on page 4-3. Either value counts, because both can be shown on a page.
