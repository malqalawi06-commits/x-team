# Smart Registration Advisor

A website that reads a student's study plan, shows the courses they can take this
semester and why, and suggests up to three schedules from a request written in Arabic
or English. One of them is marked as
recommended. Students can send the schedule they adopt to a human advisor. The site only
helps with planning. It never registers anyone.

## Run it (Windows, Python 3.12)

1. `py -3.12 -m venv .venv` then `.venv\Scripts\activate`
2. `pip install -r requirements.txt`
3. Copy `.env.example` to `.env` in this checkout only. Keep it out of Git. Leave Groq settings empty for offline use.
4. Configure Auth0 below, then run `python -m flask run` and open http://127.0.0.1:5000/login.

## Auth0 Universal Login

Create a **Regular Web Application** with the authorization code grant and token
endpoint authentication set to **Post**. Enable Universal Login and a database
connection with email/password sign-up. Enable the verification link and password
reset email templates and configure a mail provider for delivery.

For local development set `APP_ENV=development`, `AUTH_MODE=auth0` and
`APP_BASE_URL=http://127.0.0.1:5000`. Set `AUTH0_DOMAIN` to the tenant hostname
without scheme or slash, `AUTH0_CLIENT_ID` and `AUTH0_CLIENT_SECRET` from the
application, and `AUTH0_CONNECTION` to the exact database connection name
(default `Username-Password-Authentication`). Never paste secrets into source or logs.

| Application setting | Local value |
| --- | --- |
| Allowed Callback URLs | `http://127.0.0.1:5000/callback` |
| Allowed Logout URLs | `http://127.0.0.1:5000/` |
| Application Login URI (if configured) | `http://127.0.0.1:5000/authorize` |

In production use `APP_ENV=production`, HTTPS and the real origin for both
`APP_BASE_URL` and the Auth0 allowlists. Keep the trailing slash on the logout URL.
Protect and persist `instance/secret_key` and the SQLite database. Production uses
Secure, HttpOnly, SameSite=Lax cookies. Limit reset requests at the reverse proxy.
Missing configuration never enables local passwords.

### Test the flow

1. Choose **إنشاء حساب** on the login page with a test inbox. Before verification,
   check that the callback denies access and `/record/upload` redirects to login.
2. Open the verification link, return to **تسجيل الدخول**, then check that the new
   account can access its own record and gets 403 on `/admin/data`.
3. Log out and check both the local and hosted sessions. Choose **نسيت كلمة المرور؟**
   with registered and unused addresses. Both show the same message. Follow the
   [Auth0 reset link](https://auth0.com/docs/authenticate/database-connections/password-change)
   in the test inbox and sign in with the new password.
4. Repeat with another account to check plan isolation. Automated tests mock the
   identity responses and email requests. They do not establish email delivery.

### Administrator operations

Use a trusted server shell. Verify the person's identity independently and obtain
the exact Auth0 user ID (the `sub` claim) from the configured tenant. To keep an
existing account, run `flask bind-identity "<sub>" "<existing-number>"` **before**
the first verified login. Existing bindings cannot be overwritten. If both accounts
already exist, stop and review them manually. No data is merged.
After the first verified login of a new account, an operator can run
`flask set-role "<sub>" admin` or select `advisor` or `student` instead.
Roles are read from SQLite on each request.

For isolated password-based development only, set both `APP_ENV=development` and
`AUTH_MODE=local` in a separate checkout with a disposable database. Use
`flask add-user admin "Admin" --role admin` there. Never reuse production data.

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
