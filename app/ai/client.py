"""The only file that talks to Groq, so there is one place to check privacy."""
from typing import TypeVar

from flask import current_app, g
from groq import Groq
from pydantic import BaseModel

from .privacy import redact

T = TypeVar("T", bound=BaseModel)


def ask(instructions: str, student_text: str, shape: type[T]) -> T:
    """Send the logged-in student's text and get back a filled-in `shape`.

    `instructions` must be our own fixed text. Anything the student typed or
    uploaded goes in `student_text`, where it is redacted and treated as data.
    """
    key = current_app.config["GROQ_API_KEY"]
    if not key:
        raise RuntimeError("GROQ_API_KEY is missing. Add it to .env")
    reply = Groq(api_key=key, timeout=30).chat.completions.create(
        model=current_app.config["GROQ_TEXT_MODEL"],
        temperature=0,
        messages=[
            {"role": "system", "content": instructions},
            {"role": "user", "content": redact(student_text, g.user["name"], g.user["number"])},
        ],
        response_format={
            "type": "json_schema",
            "json_schema": {
                "name": shape.__name__,
                "strict": True,
                "schema": shape.model_json_schema(),
            },
        },
    )
    return shape.model_validate_json(reply.choices[0].message.content)
