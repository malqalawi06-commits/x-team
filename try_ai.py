"""Try the AI parts by hand: python try_ai.py   (needs GROQ_API_KEY in .env)"""
import sys

from flask import g

from app import create_app
from app.ai.guide import search_guide
from app.ai.understand import understand_request

for stream in (sys.stdin, sys.stdout):
    stream.reconfigure(encoding="utf-8")


def show_request(text):
    request = understand_request(text)
    for title, wishes in (("Conditions", request.conditions), ("Preferences", request.preferences)):
        print(f"{title}:")
        for field, value in wishes.model_dump(mode="json").items():
            if value:
                print(f"  {field} = {value}")
    print("Not understood:", request.not_understood or "nothing")


def show_guide(text):
    sources = search_guide(text)
    for source in sources:
        print(f"Article {source.article}, page {source.page}: {source.quote}")
    if not sources:
        print("The guide has no answer.")


with create_app({"DATABASE": ":memory:"}).app_context():
    g.user = {"name": "Test Student", "number": "0000-0000"}
    while True:
        choice = input("\n1 = schedule request, 2 = guide question, Enter = quit: ").strip()
        if not choice:
            break
        if choice not in ("1", "2"):
            continue
        text = input("Write it: ").strip()
        if not text:
            continue
        try:
            (show_request if choice == "1" else show_guide)(text)
        except Exception as error:
            print("Error:", error)
