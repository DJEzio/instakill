"""FastAPI dependencies for the Week 9 features. The tests replace them with fakes (app.dependency_overrides)."""
from app import moderation
from app.llm import LLMClient


def get_spam_filter():
    """The active filter from SPAM_FILTER (classifier | llm | off). An unknown value disables flagging."""
    try:
        return moderation.make_filter()
    except ValueError:
        return None


def get_llm_client():
    return LLMClient()


def get_classifier_filter():
    return moderation.make_filter("classifier")


def get_llm_filter():
    return moderation.make_filter("llm")
