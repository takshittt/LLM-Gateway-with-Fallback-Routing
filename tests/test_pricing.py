from app.pricing import cost_in_micro_dollars, get_price


def test_known_model_has_a_price():
    assert get_price("gpt-4o-mini") is not None


def test_unknown_model_has_no_price():
    assert get_price("made-up-model") is None


def test_one_million_input_tokens():
    price = get_price("gpt-4o-mini")
    assert cost_in_micro_dollars(price, 1_000_000, 0) == 150_000  # $0.15


def test_input_and_output_are_added():
    price = get_price("gpt-4o-mini")
    assert cost_in_micro_dollars(price, 1000, 500) == 450  # 150 + 300


def test_tiny_request_rounds_up():
    price = get_price("gpt-4o-mini")
    assert cost_in_micro_dollars(price, 1, 0) == 1  # 0.15 becomes 1