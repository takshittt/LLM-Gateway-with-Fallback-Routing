import math

from pydantic import BaseModel


class Price(BaseModel):
    input: float   # dollars per 1 million input tokens
    output: float  # dollars per 1 million output tokens


PRICES: dict[str, Price] = {
    "gpt-4o": Price(input=2.50, output=10.00),
    "gpt-4o-mini": Price(input=0.15, output=0.60),
}


def get_price(model: str) -> Price | None:
    return PRICES.get(model)


def cost_in_micro_dollars(price: Price, input_tokens: int, output_tokens: int) -> int:
    """1,000,000 micro-dollars = $1. Rounds up, so no request is free."""
    cost = input_tokens * price.input + output_tokens * price.output
    return math.ceil(cost)