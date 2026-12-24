from ..models import Source


def get_article(number: int) -> Source:
    """An exact quote from an article. The rules use this for their sources."""
    raise NotImplementedError("get_article")


def search_guide(question: str) -> list[Source]:
    """Exact quotes that answer the question. Empty = the guide has no answer.

    Compare with privacy.normalise on both sides, but return the original text.
    """
    raise NotImplementedError("search_guide")
