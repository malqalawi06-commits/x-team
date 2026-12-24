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

| Folder | Owner | Contents |
|---|---|---|
| `app/rules/` | Member 1 | The nine rules and the schedule builder |
| `app/files/` | Member 2 | CSV upload, plan reading, GPA |
| `app/ai/`, `app/routes/`, `app/templates/` | Member 3 | Groq, guide search, pages |
| `app/models.py` | Everyone | Shared data shapes: agree before changing them |

Functions that raise `NotImplementedError` are the to-do list. Their pages say
"not built yet" until then.

Only `app/ai/client.py` may call Groq: it removes the student's name and number.
