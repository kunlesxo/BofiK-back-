# Bofik backend

1. `python -m venv .venv` then activate it.
2. `pip install -r requirements.txt`
3. `cp .env.example .env` and fill it in.
4. `python manage.py migrate`
5. `python manage.py setup_staff_roles` (creates roles and permissions; run again after changes).
6. `python manage.py runserver`

Tests: `python manage.py test` (about 4 minutes).
Daily job: `python manage.py activate_staff_assignments` (schedule it, for example with cron).
