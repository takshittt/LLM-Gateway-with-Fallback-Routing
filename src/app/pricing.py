import json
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


DEFAULT_OUTPUT_TOKENS = 1000  # our guess when the request sets no limit


def estimate_cost(price: Price, body: dict) -> int:
    """A guess made before the call, because we don't know the real tokens yet."""
    input_tokens = len(json.dumps(body.get("messages"))) // 4  # about 4 letters per token

    output_tokens = body.get("max_completion_tokens") or body.get("max_tokens")
    if not isinstance(output_tokens, int) or output_tokens < 1:
        output_tokens = DEFAULT_OUTPUT_TOKENS

    return cost_in_micro_dollars(price, input_tokens, output_tokens)
