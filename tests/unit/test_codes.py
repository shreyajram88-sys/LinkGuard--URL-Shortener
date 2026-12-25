import pytest

from app.services import codes


def test_generated_code_is_seven_base62_characters():
    code = codes.generate_code()
    assert len(code) == 7
    assert code.isascii() and code.isalnum()


def test_generator_never_returns_a_reserved_route(monkeypatch):
    letters = iter("metrics" + "abcdefg")
    monkeypatch.setattr(codes.secrets, "choice", lambda _: next(letters))
    assert codes.generate_code() == "abcdefg"


def test_alias_is_lowercased():
    assert codes.validate_alias("My-Portfolio") == "my-portfolio"


@pytest.mark.parametrize("alias", ["ab", "a" * 33, "has space", "a/b", "-abc", "abc-", "api", "Metrics", "ünï"])
def test_bad_aliases_are_rejected(alias):
    with pytest.raises(codes.AliasRejected):
        codes.validate_alias(alias)
