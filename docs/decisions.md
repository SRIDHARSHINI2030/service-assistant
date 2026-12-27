# Decisions

**The program decides what is shown, not the model.** A model that is asked politely not to guess still guesses now and then. So it has to hand in each sentence with the source and the exact words it rests on, and `assistant/check.py` compares them. One sentence that fails holds the whole answer back, because half an answer to a technician at an open unit can be worse than none.

**The check is strict on purpose.** In the final test it held back six answers that were right. The technician then reads "I do not know", sees the page, and the question goes to a person. That costs a few minutes. A wrong pressure costs more.

**Past jobs are searched with the rights of the person who asks.** The row rule of the table lets a technician see only their own branch. The model never holds a job of another branch, so no wording can bring one out. Nothing about branches stands in the instructions for the model.

**The model has no tools.** It reads up to 23 sources and writes a few sentences. It cannot search, open or change anything.

**Two searches, put together by their places.** The search by words finds part numbers and names. The search by meaning finds "won't turn over" where the manual says "motor does not rotate". Their scores cannot be compared, so the places in the two lists are added up (reciprocal rank fusion). On the open questions the right page was among the ten that the model gets in 35 of 35 cases. A second model that sorts the results again was tried three times. It gained one to four places and cost 0.5 to 1.6 seconds, so it was left out.

**No index for the search by meaning.** The usual index for it looks at a part of the entries and can miss some. Reading all 5,300 passages of the manuals takes a few milliseconds, and the jobs of one branch take under 60.

**The jobs of a branch are stored next to each other.** Before that, a question that names no unit read all 250,000 jobs twice and took 235 ms. Reading one branch takes 96 ms.

**The search runs on the company's own computer.** The model for the meaning (bge-small-en-v1.5, 70 MB) needs no graphics card. A question costs 7 ms, and nothing leaves the house for it.

**The small model of the provider.** On the open questions the larger one, Gemini 3.8 Flash, answered 2 of 50, because it was overloaded and its free version allows 20 questions a day. The two answers took 43 and 48 seconds. The comparison that the brief asked for was not possible. Gemini 3.5 Flash-Lite handled 47 or 48 of the 50 right with low thinking.

**The question is saved before the model is asked.** The pages are on the phone after a tenth of a second, and the answer follows. If the model is down, the technician already has the pages.

**No connection is held while the model thinks.** Otherwise ten slow answers would block the database for everybody.

**Customers are taken out before anything is sent.** Names are compared with the customers of the branch, streets and phone numbers by their form. This happens in the database, which is the only place that knows the names.

**A warning is copied from the page, never written by the model.** The signs are pictures in the manuals. Their text was read once for all 702 of them and is stored with the page.

**A kept reply is a source like a page.** The lead technician's words go through the same check. A kept reply counts only for its own branch, because a trick that works on the units in Nashville can be wrong for those in Lexington.

**A limit for each person and for each day.** 30 questions an hour for one person, 500 a day for the company. The first stops one account from using up everything, the second is the highest bill a day can bring. At the list price of December 27, 2026 that is about $1.50.

**One service in Python beside the platform.** It uses the sign-in, the accounts and the row rules of the field service platform. The platform's own code is not changed.

**pypdfium2 for the pictures of the pages.** PyMuPDF is better known, but its free license would oblige the client to publish the code.
