import html
from contextlib import contextmanager
from pathlib import Path

import psycopg2
from fastapi import FastAPI, Form, HTTPException
from fastapi.responses import HTMLResponse, RedirectResponse

from daari import bound

app = FastAPI()

# The certificates that Amazon signs its databases with.
CERTIFICATES = Path(__file__).with_name("rds-ca.pem")

# The lock lets only one copy of the app create the table at a time.
TABLE = """
SELECT pg_advisory_xact_lock(1);
CREATE TABLE IF NOT EXISTS items (
    id    bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    text  text NOT NULL,
    done  boolean NOT NULL DEFAULT false,
    added timestamptz NOT NULL DEFAULT now()
)
"""
table_ready = False


def binding():
    return bound("host", "port", "username", "password", "dbName")


@contextmanager
def database():
    """A cursor on the bound database. Saves on success, undoes everything on an error."""
    global table_ready
    db = binding()
    if db is None:
        raise HTTPException(503, "No database is bound to this app yet.")
    try:
        connection = psycopg2.connect(
            host=db["host"],
            port=db["port"],
            user=db["username"],
            password=db["password"],
            dbname=db["dbName"],
            # Encrypt, and check that this really is the database. "disable" is only for your own computer.
            sslmode="disable" if db.get("sslmode") == "disable" else "verify-full",
            sslrootcert=str(CERTIFICATES),
            connect_timeout=5,
        )
        try:
            with connection, connection.cursor() as cursor:
                if not table_ready:
                    cursor.execute(TABLE)
                yield cursor
            table_ready = True
        finally:
            connection.close()
    except psycopg2.Error as error:
        reason = str(error).rsplit("failed: ", 1)[-1].strip()  # without the database's address
        print(f"Database error: {reason}", flush=True)
        raise HTTPException(503, "The database didn't answer. Try again in a moment.") from None


def read_items():
    with database() as cursor:
        cursor.execute("SELECT id, text, done FROM items ORDER BY done, id LIMIT 100")
        return [{"id": id, "text": text, "done": done} for id, text, done in cursor.fetchall()]


@app.get("/", response_class=HTMLResponse)
def home():
    if binding() is None:
        return PAGE.replace("ITEMS", "<p>No database is bound to this app yet.</p>")
    rows = "".join(
        f'<li><form method="post" action="/items/{item["id"]}/toggle">'
        f'<button aria-label="Tick or untick">{"☑" if item["done"] else "☐"}</button> {html.escape(item["text"])}</form></li>'
        for item in read_items()
    )
    return PAGE.replace("ITEMS", f"{FORMS}<ul>{rows}</ul>")


@app.get("/items")
def items():
    return read_items()


@app.post("/items")
def add(text: str = Form(max_length=200)):
    if text.strip():
        with database() as cursor:
            cursor.execute("INSERT INTO items (text) VALUES (%s)", (text.strip(),))
    return RedirectResponse("/", status_code=303)


@app.post("/items/{item_id}/toggle")
def toggle(item_id: int):
    with database() as cursor:
        cursor.execute("UPDATE items SET done = NOT done WHERE id = %s", (item_id,))
    return RedirectResponse("/", status_code=303)


@app.post("/clear")
def clear():
    with database() as cursor:
        cursor.execute("DELETE FROM items WHERE done")
    return RedirectResponse("/", status_code=303)


FORMS = """
<form method="post" action="/items">
  <input name="text" maxlength="200" placeholder="What do we need?" aria-label="New item" required autofocus>
  <button>Add</button>
</form>
<form method="post" action="/clear"><button>Clear ticked items</button></form>
"""

PAGE = """<!doctype html>
<html lang="en">
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Team list</title>
<style>
  body { font: 1.1rem system-ui, sans-serif; max-width: 32rem; margin: 3rem auto; padding: 0 1rem; }
  input, button { font: inherit; padding: .3rem .6rem; }
  ul { list-style: none; padding: 0; }
  li { margin: .6rem 0; }
  form { margin: .6rem 0; }
</style>
<h1>Our launch list</h1>
ITEMS
</html>
"""
