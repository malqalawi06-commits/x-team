import pytest

from werkzeug.security import generate_password_hash

from app import create_app
from app.routes import auth


@pytest.fixture(autouse=True)
def quick_passwords(monkeypatch):
    """Real password hashing is slow on purpose. The tests do not need that."""
    monkeypatch.setattr(auth, "generate_password_hash",
                        lambda password: generate_password_hash(password, "pbkdf2:sha256:1"))


@pytest.fixture
def app(tmp_path):
    return create_app({
        "TESTING": True,
        "AUTH_MODE": "local",
        "SECRET_KEY": "test",
        "DATABASE": str(tmp_path / "test.db"),
        "GROQ_API_KEY": "",  # tests never call Groq by accident
    })


@pytest.fixture
def login(app):
    """login("1", role="admin") creates that user and returns their browser."""
    def make(number, name="Test User", role="student"):
        result = app.test_cli_runner().invoke(
            args=["add-user", number, name, "--role", role, "--password", "pw"]
        )
        assert result.exit_code == 0, result.output
        client = app.test_client()
        reply = client.post("/login", data={"number": number, "password": "pw"})
        assert reply.status_code == 302
        return client
    return make
