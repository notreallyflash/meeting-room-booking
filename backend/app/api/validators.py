"""Reusable checks for request fields."""

from pydantic import AfterValidator


def _reject_nul(value: str | None) -> str | None:
    # PostgreSQL text cannot hold NUL, so the database would refuse the value
    # with an error (a 500). Refuse it here instead, as a normal 422.
    if value is not None and "\x00" in value:
        raise ValueError("must not contain NUL characters")
    return value


# Add to a str field with Annotated[str, ..., NoNul].
NoNul = AfterValidator(_reject_nul)
