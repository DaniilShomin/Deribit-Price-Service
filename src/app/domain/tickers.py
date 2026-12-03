"""Domain-level ticker definitions."""

from enum import StrEnum


class Ticker(StrEnum):
    """Supported Deribit index tickers.

    Values match the ``index_name`` parameter of Deribit's
    ``public/get_index_price`` endpoint and are also used as API and database
    identifiers.
    """

    BTC_USD = "btc_usd"
    ETH_USD = "eth_usd"
