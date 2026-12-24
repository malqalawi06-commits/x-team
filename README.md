# Smart Registration Advisor

A website that reads a student's study plan, shows the courses they can take this
semester and why, and suggests up to three schedules from a request written in Arabic
or English. One of them is marked as
recommended. Students can send the schedule they adopt to a human advisor. The site only
helps with planning. It never registers anyone.

## Run it (Windows, Python 3.12)

1. `py -3.12 -m venv .venv` then `.venv\Scripts\activate`
2. `pip install -r requirements.txt`
3. `copy .env.example .env`, then put a Groq key in `.env`. Without a key a simpler built-in reader is used.
4. `flask add-user admin "Admin" --role admin` and `flask add-user advisor1 "Advisor" --role advisor` (each asks for a password)
5. `flask run`, then open http://127.0.0.1:5000

## First use

1. Log in as the administrator and upload `data/catalog.csv`, then `data/timetable_2026-2.csv`.
2. Log out and choose **Start Registration Planning**. Students create their own accounts.
3. Upload a plan, for example `data/plans/s1001-plan.pdf`, and follow the six steps.
4. Adopt a schedule and open **Ask an advisor**. Log in as the advisor to reply.

`data/report-sample/plan-report.pdf` belongs to a different catalog. Upload the catalog
and timetable in `data/report-sample/` before using it. Replacing the catalog asks
students to confirm their records again.

Reading a plan from an image uses the text recognition built into Windows.

## Tests

`python -m pytest` runs everything. It needs no key and no internet connection.
`python try_ai.py` is the one check that calls Groq.

## Where things are

| Folder | What it does |
|---|---|
| `app/routes/` | One file per part of the site: pages, accounts, record, planning, advisors, administrator |
| `app/files/` | Reads plans (PDF, image) and the two CSV files |
| `app/rules/` | Hours and GPA, the nine rules, the schedule builder. No AI |
| `app/ai/` | Understands the request, searches the guide and picks the recommended schedule from a valid list. Only `client.py` calls Groq, and it removes the student's name and number first |
| `app/models.py`, `app/db.py` | The shared data shapes and the SQLite database |
| `app/templates/`, `app/static/` | The pages |

[ARCHITECTURE.md](ARCHITECTURE.md) explains the design, the rules and the known limits.
The files in `data/` are the originals and must not be edited.
