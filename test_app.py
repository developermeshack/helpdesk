import re

import pytest

from app import create_app

PASSWORD = "a-long-test-password"


@pytest.fixture
def app(tmp_path):
    return create_app(tmp_path / "test.db", "test-key")


class Browser:
    """A test client that sends the page's form token, as a real browser would."""

    def __init__(self, app):
        self.client = app.test_client()

    def get(self, path):
        return self.client.get(path)

    def post(self, path, page="/", **form):
        html = self.client.get(page, follow_redirects=True).text
        token = re.search(r'name="csrf" value="(\w+)"', html).group(1)
        return self.client.post(path, data={"csrf": token, **form}, follow_redirects=True)


@pytest.fixture
def person(app):
    def register(email, staff=False):
        browser = Browser(app)
        browser.post("/register", page="/register", email=email, password=PASSWORD)
        if staff:
            app.test_cli_runner().invoke(args=["make-staff", email])
        return browser
    return register


def raise_ticket(browser, title="Printer offline", priority="High"):
    return browser.post("/tickets", title=title, body="It stopped today.", priority=priority)


def test_login_is_needed(app):
    response = app.test_client().get("/")
    assert response.status_code == 302 and "/login" in response.location


def test_raise_and_reply(person):
    user = person("user@example.com")
    assert "Printer offline" in raise_ticket(user).text
    assert "Any update?" in user.post("/tickets/1/messages", body="Any update?").text


def test_people_cannot_open_other_tickets(person):
    raise_ticket(person("one@example.com"))
    other = person("two@example.com")
    assert other.get("/tickets/1").status_code == 404
    assert other.post("/tickets/1/messages", body="hi").status_code == 404
    assert "Printer offline" not in other.get("/").text


def test_only_staff_change_status(person):
    user = person("user@example.com")
    raise_ticket(user)
    assert user.post("/tickets/1/status", status="Closed").status_code == 403
    staff = person("staff@example.com", staff=True)
    staff.post("/tickets/1/status", status="Closed")
    assert "Printer offline" in staff.get("/?status=Closed").text
    assert "Printer offline" not in staff.get("/?status=Open").text


def test_high_priority_comes_first(person):
    user = person("user@example.com")
    raise_ticket(user, "Minor thing", "Low")
    raise_ticket(user, "Server down", "High")
    page = user.get("/").text
    assert page.index("Server down") < page.index("Minor thing")


def test_wrong_password_and_duplicate_email(app, person):
    person("user@example.com")
    visitor = Browser(app)
    page = visitor.post("/login", page="/login", email="user@example.com", password="nope").text
    assert "Wrong email or password" in page
    page = visitor.post("/register", page="/register", email="USER@example.com", password=PASSWORD).text
    assert "already has an account" in page


def test_short_password_is_refused(app):
    page = Browser(app).post("/register", page="/register", email="a@example.com", password="short").text
    assert "at least 10" in page


def test_forms_need_a_token(app):
    assert app.test_client().post("/login", data={"email": "a", "password": "b"}).status_code == 400


def test_messages_are_escaped(person):
    user = person("user@example.com")
    raise_ticket(user)
    page = user.post("/tickets/1/messages", body="<script>alert(1)</script>").text
    assert "<script>alert" not in page
