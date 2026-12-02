"""Display assembled delayed MNQ market events through TWS Paper."""

import asyncio

from ib_insync import IB, Future

from investiq.refactoring.contracts.inputs.market import MarketTradeReceived
from investiq.refactoring.ibkr_delayed_market_data_adapter import (
    IBKRDelayedMarketDataAdapter,
    IBKRQuoteFeed,
)
from investiq.refactoring.ibkr_instruments import IBKRInstruments

HOST = "127.0.0.1"
PORT = 7497
CLIENT_ID = 12
DURATION_SECONDS = 30
SYMBOL = "MNQ:202612"

def on_market_trade(event: MarketTradeReceived) -> None:
    """Display one canonical event assembled from delayed quote fields."""
    print(event)


async def main() -> None:
    """Connect, subscribe to delayed MNQ data, and release resources."""

    ib = IB()
    ib.errorEvent += print

    try:
        await ib.connectAsync(HOST, PORT, CLIENT_ID, timeout=30)

        contracts = await ib.qualifyContractsAsync(
            Future(
                symbol="MNQ",
                lastTradeDateOrContractMonth="202612",
                exchange="CME",
                currency="USD",
            )
        )
        if len(contracts) != 1:
            raise RuntimeError("Could not qualify MNQ December 2026")

        contract = contracts[0]
        print(f"Requesting delayed data for {contract.localSymbol}")

        ib.reqMarketDataType(3)
        feed = IBKRQuoteFeed(ib)
        adapter = IBKRDelayedMarketDataAdapter(
            IBKRInstruments({SYMBOL: contract}),
            SYMBOL,
            feed=feed,
            publish_market_trade=on_market_trade
        )

        adapter.start()

        try:
            await asyncio.sleep(DURATION_SECONDS)
        finally:
            adapter.stop()

    finally:
        ib.disconnect()


if __name__ == "__main__":
    asyncio.run(main())
