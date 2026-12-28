"""What the requests of an API key cost: the price lists of OpenAI and Anthropic, and the prices of a profile."""

from collections.abc import Mapping
from dataclasses import dataclass

# The day the lists were read. A profile may give newer prices in [prices."model"].
CHECKED = "28.12.2026"


@dataclass(frozen=True)
class Price:
    """Dollars for a million tokens."""

    input: float
    cached_input: float
    output: float


# Prompts up to 100 000 tokens; the batches of a book are far shorter.
PRICES = {
    "gpt-6-luna": Price(0.10, 0.01, 0.50),
    "gpt-6.1-terra": Price(1, 0.05, 5),
    "gpt-6-sol": Price(2, 0.20, 10),
    "gpt-6.1-sol": Price(2, 0.10, 10),
    "gpt-6.2-sol": Price(2, 0.10, 10),
    "gpt-6.2-astra": Price(8, 0.40, 40),
    "claude-fable-5-2": Price(8, 0.20, 40),
    "claude-fable-5-1": Price(10, 0.25, 50),
    "claude-fable-5": Price(10, 1, 50),
    "claude-opus-5-6": Price(4, 0.20, 20),
    "claude-opus-5-5": Price(4, 0.20, 20),
    "claude-opus-5": Price(5, 0.50, 25),
    "claude-opus-4-8": Price(5, 0.50, 25),
    "claude-opus-4-7": Price(5, 0.50, 25),
    "claude-opus-4-6": Price(5, 0.50, 25),
    "claude-sonnet-5-6": Price(2, 0.10, 10),
    "claude-sonnet-5-5": Price(2, 0.10, 10),
    "claude-sonnet-5": Price(2, 0.20, 10),
    "claude-sonnet-4-6": Price(3, 0.30, 15),
    "claude-haiku-5-5": Price(0.10, 0.01, 0.50),
    "claude-haiku-4-5": Price(1, 0.10, 5),
}
# The others are subscriptions, which take no money for a request.
PAID_PROVIDERS = frozenset({"openai-api", "anthropic-api"})
# Writing to the cache of a provider costs a quarter more than plain input.
_WRITE = 1.25


@dataclass(frozen=True)
class Tokens:
    """What one model was billed for. ``input`` has the cached and the written tokens too."""

    input: int = 0
    cached_input: int = 0
    written: int = 0
    output: int = 0
    requests: int = 0

    def __add__(self, other: "Tokens") -> "Tokens":
        return Tokens(self.input + other.input, self.cached_input + other.cached_input, self.written + other.written, self.output + other.output, self.requests + other.requests)


def price_of(model: str, own: Mapping[str, Price]) -> Price | None:
    return own.get(model) or PRICES.get(model)


def cost(tokens: Mapping[str, Tokens], own: Mapping[str, Price]) -> float | None:
    """Dollars for the tokens by model, or None when the price of a model is not known."""
    total = 0.0
    for model, used in tokens.items():
        if (price := price_of(model, own)) is None:
            return None
        plain = max(0, used.input - used.cached_input - used.written)
        total += (plain * price.input + used.cached_input * price.cached_input + used.written * price.input * _WRITE
                  + used.output * price.output) / 1e6
    return total


def expected_cost(requests: Mapping[str, int], past: Mapping[str, Tokens], own: Mapping[str, Price]) -> float | None:
    """Dollars for so many new requests by model, by what a request to each has cost so far, or None when one was never asked."""
    total = 0.0
    for model, amount in requests.items():
        if not amount:
            continue
        used = past.get(model)
        if used is None or not used.requests or (paid := cost({model: used}, own)) is None:
            return None
        total += paid / used.requests * amount
    return total


def dollars(amount: float) -> str:
    """$0,004 · $0,37 · $12,40 · $1250"""
    digits = 0 if amount >= 1000 else 2 if amount >= 0.01 else 4
    return "$" + f"{amount:.{digits}f}".replace(".", ",")


def price_note(own: Mapping[str, Price], models: Mapping[str, Tokens]) -> str:
    """Where the prices come from, for the message with an amount."""
    return "по ценам из профиля" if all(model in own for model in models) else f"по ценам на {CHECKED}"
