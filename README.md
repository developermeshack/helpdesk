# Helpdesk

An IT support ticket system. People raise tickets and follow the replies. Support staff see every ticket, answer, and change the status.

**Built with:** Python, Flask, SQLite, Jinja templates

## Run it

```
python3 -m venv venv
source venv/bin/activate      # Windows: venv\Scripts\activate
pip install -r requirements.txt
python app.py
```

Open http://localhost:5000 and create an account. To make that account staff:

```
flask make-staff you@example.com
```

## Test it

```
pytest
```

## Security

- Passwords are hashed, never stored as text.
- People can only open their own tickets, and only staff can change a status. Both rules are checked on the server and covered by tests.
- Every form carries a token, so another website can't submit it for a logged-in user.

## Before putting it online

Set `SECRET_KEY` to a long random value, serve it over HTTPS with `HTTPS=1`, and run it with a production server such as Gunicorn. It doesn't yet limit login attempts, confirm email addresses or reset passwords.
