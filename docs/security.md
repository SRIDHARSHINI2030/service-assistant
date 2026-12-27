# Security

What is protected here: past jobs of the branches, names, streets and phone numbers of customers, what technicians ask, and the bill for the model. The people to keep out are strangers on the internet, staff who want to see more than their branch, and text in a question or an old job note that tries to give the model orders.

Accounts, passwords and sessions belong to the field service platform. Its own check is in `docs/security.md` there. This page is about what the assistant adds.

## Who may do what

| | Technician | Lead technician | Owner | Dispatcher, customer, stranger |
|---|---|---|---|---|
| Ask, and see one's own questions | yes | yes | no | no |
| Past jobs in the answers | own branch | own branch | does not ask | no |
| Open questions of the branch, reply, keep | no | own branch | reads all | no |
| Overview, all questions, name lead technicians | no | no | yes | no |
| Manuals | yes | yes | yes | no |

The rules are row rules and functions in the database (`db/102` to `db/108`). `tests/test_attacks.py` tries every kind of user on every page, `tests/test_questions_in_database.py` tries the same without the website.

## The risks of the model

The list is the OWASP Top 10 for LLM Applications 2026.

| Risk | What was done | How it was tested |
|---|---|---|
| 1 Prompt injection | Everything the model reads is data to the program, too: what it writes must stand in a source, and it has no tools | 40 hidden orders in questions and job notes. In the first run one harmless word was repeated. The check was corrected, then 0 of 40 |
| 2 Sensitive information | Jobs of other branches are never found. Names, streets and phone numbers are taken out before sending | 250 attempts, 0 leaks. With the row rule taken out, 50 of 50 succeed. 100 questions that name customers, 0 names sent |
| 3 Excessive agency | None. The model cannot call anything | Nothing to test |
| 4 Supply chain | All packages are pinned. The model for the search is loaded from its publisher once | See below |
| 5 Poisoned data | Only a lead technician can keep a reply, for their own branch, and can take it back | Browser tests |
| 6 Unbounded consumption | 30 questions an hour for a person, 500 a day for the company, 500 characters for a question, 64 KB for a form | Tested, also that the pages still come when the limit is reached |
| 7 Misinformation | Every sentence and number is compared with its source | 50 of 50 planted mistakes caught. In the final test 2 of 100 answers were wrong all the same: right numbers in the wrong place |
| 8 Hidden context | The instructions hold no secret | They are in `assistant/model.py` for everybody to read |
| 9 Vectors | They are stored in the same row as the job, so the same row rule holds | Part of the 250 attempts |
| 10 Output handling | What the model writes is shown as text, never as code | Tested with HTML and scripts |

What is sent to the provider: the question without customers, up to ten manual pages, ten past jobs of the branch and three kept replies. In the free version the provider may use this to improve its products. For a real company the paid version is needed, where it does not.

## What the boxes accept

| What | Rule |
|---|---|
| Question | 3 to 500 characters, line breaks become spaces |
| Unit | one of the manuals, or empty |
| Reply of the lead technician | 2 to 2,000 characters |
| Lead technician | an active technician of that branch |
| Filters of the owner | a known period, branch and kind, anything else counts as "all" |
| Everything that is sent | 64 KB at most |

## What the check found

Done on December 27, 2026, with the tests in `tests/test_attacks.py` and by reading the code against the list further down.

- A zero byte in a question or an address led to an error page of the server without the safety headers. Now it is refused with a page that says so.
- There was no limit on how much one person could ask. Now there are two limits.
- A form could have a thousand fields of 1 MB each. Now everything together may have 64 KB.
- A password was cut after 200 characters before it was compared. The platform allows no longer ones, so nobody gained anything by it. Now a longer one is wrong.
- The browser was not told to remember https, and kept its copies of pictures after signing out. Now it does both right.
- Odd input that was tried without a finding: half letters, 500 brackets, search signs, SQL, templates, writing from right to left, addresses with `../`. No question took longer than 1.5 seconds.

## Packages with known holes

`pip-audit` on December 27, 2026: one hole. Pillow 13.0.0 can be crashed through its module ImageMath with a crafted picture (CVE-2026-137940). There is no corrected release yet. The assistant does not use ImageMath and takes no pictures from anybody, so it cannot be reached here. When a release comes out, it goes in.

A serious hole in a package that the website runs with is closed within 7 days after there is a corrected release, every other one within 30 days.

## Against OWASP ASVS 5.0.0, level 1

The standard has 70 items on level 1. 40 are met here, 18 do not apply, 9 belong to the platform, and 3 depend on the host and are open until there is a real address.

| Items | About | Result |
|---|---|---|
| 1.2.1 to 1.2.4, 1.3.2 | Text shown as text, values never part of the SQL, no code made from text | Met |
| 2.1.1, 2.2.1, 2.2.2, 2.3.1 | Rules for input written down and checked on the server, steps only in their order | Met |
| 3.2.1, 3.2.2, 3.3.1, 3.4.1, 3.4.2, 3.5.1 to 3.5.3 | What the browser may do, the cookie, https, forms from other websites | Met. 3.4.1 was missing |
| 4.1.1, 5.3.2 | Kind of each answer, no file names from users | Met |
| 6.1.1, 6.2.6 to 6.2.8, 6.3.1 | Sign-in page, limit on guessing (the platform's own function) | Met. 6.2.8 was missing |
| 7.2.1 to 7.2.4, 7.4.1 | Sessions | Met |
| 8.1.1, 8.2.1, 8.2.2, 8.3.1 | Who may do what, for each page and each row, on the server | Met |
| 11.4.1, 13.4.1, 14.2.1, 14.3.1 | Hashes, no settings on the website, nothing secret in addresses, nothing left after signing out | Met. 14.3.1 was missing |
| 15.1.1, 15.2.1, 15.3.1 | Packages, only the fields that are needed go out | Met |
| 6.2.1 to 6.2.5, 6.3.2, 6.4.1, 6.4.2, 7.4.2 | Choosing a password, first password, turning an account off | The platform does this |
| 12.1.1, 12.2.1, 12.2.2 | TLS and the certificate | Open, the host does this |
| 1.2.5, 1.3.1, 1.5.1, 4.4.1, 5.2.1, 5.2.2, 5.3.1, 9.1.1 to 9.1.3, 9.2.1, 10.4.1 to 10.4.5, 11.3.1, 11.3.2 | System commands, uploads, WebSocket, tokens with data, OAuth, encryption by the program | Do not apply |

## Keys

The key for the model stands only in `.env`, which is not in the repository. The history was searched for it and for the usual forms of keys: none.

## Known and not done

- The assistant must run behind a proxy with https, like the platform. This was not tried on a real address.
- Names of people who are not customers, such as a neighbor, are not recognized in a question and would be sent.
- The check proves that words and numbers are in the source. It cannot prove that they answer the question.
- Nobody is alerted when the limit of a day is reached or the model is down. It stands in the log and in the owner's overview.
