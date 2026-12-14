import pytest

from bulat.text_keys import LOOKALIKE_LATIN, has_mixed_word, lookalike_key


@pytest.mark.parametrize("a, b", [
    ("C255", "С255"), ("-10x200", "-10×200"), ("-10x200", "-10х200"), ("12X18H10T", "12Х18Н10Т"),
    ("ГOCT 8509", "ГОСТ 8509"), ("К1", "K1"), ("С2\u200b55", "С255"), ("  С255 ", "с255"), ("Лист  10", "Лист 10"),
])
def test_same_key(a, b):
    assert lookalike_key(a) == lookalike_key(b)


@pytest.mark.parametrize("a, b", [("S235", "С235"), ("С255", "С2S5"), ("О1", "01"), ("I20Б1", "120Б1")])
def test_different_key(a, b):
    assert lookalike_key(a) != lookalike_key(b)


def test_empty():
    assert lookalike_key("") == ""


def test_table_is_read_only():
    with pytest.raises(TypeError):
        LOOKALIKE_LATIN["z"] = "з"  # type: ignore[index]


@pytest.mark.parametrize("text, mixed", [
    ("ГOCT 8509", True), ("09Г2C", True), ("С255", False), ("C255", False), ("S235JR", False),
    ("I20Б1", False), ("Уголок 50x5", False), ("", False), ("255", False),
])
def test_mixed_word(text, mixed):
    assert has_mixed_word(text) is mixed
