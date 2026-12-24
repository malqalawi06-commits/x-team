import pytest

from app import create_app


@pytest.fixture
def app(tmp_path):
    return create_app({
        "TESTING": True,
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
