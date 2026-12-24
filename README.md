# x-team: Smart Registration Advisor

Reads a student's study plan, understands a request in Arabic or English, and
suggests schedules that follow the registration rules. It never registers anyone.

## Run it (Windows, Python 3.12)

1. `py -3.12 -m venv .venv` then `.venv\Scripts\activate`
2. `pip install -r requirements.txt`
3. `copy .env.example .env`, then put your Groq key in `.env`
4. `flask add-user admin "Admin" --role admin` and `flask add-user s1001 "Student Name"` (each asks for a password)
5. `flask run --debug`, then open http://127.0.0.1:5000

Run the tests with `python -m pytest`.

## Who owns what

| Owner | Files |
|---|---|
| Interface and database | `app/templates/`, `app/static/`, `app/routes/`, `app/db.py`, `app/schema.sql`, `app/files/tables.py` |
| Backend | `app/rules/` |
| Agent | `app/ai/`, `app/files/plan.py` |
| Everyone | `app/models.py`: agree before changing it |

The full task list is in [TASKS.md](TASKS.md).

Functions that raise `NotImplementedError` are the to-do list. Their pages say
"not built yet" until then.

Only `app/ai/client.py` may call Groq: it removes the student's name and number.

## Registration rules

See [ARCHITECTURE.md](ARCHITECTURE.md) for the rule IDs, assumptions and data flow.
Run the backend checks with `python -m pytest tests/test_rules.py tests/test_plan_examples.py`.
They use the supplied CSV files and anonymized plan transcriptions, with no API key or network access.
