from importlib import import_module

import pytest


@pytest.mark.parametrize(
    "module",
    [
        "langgraph.graph",
        "google.genai",
        "langchain_google_genai",
        "pydantic",
        "fastapi",
        "sqlalchemy",
        "streamlit",
        "langsmith",
        "sklearn.linear_model",
        "pandas",
        "dotenv",
    ],
)
def test_dependency_import(module):
    import_module(module)
