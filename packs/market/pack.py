"""Market: order books. Bodies post bids and offers on a market; what they put up is held in escrow, the books match
by best price and then by who came first, and every match is a trade at the price that was waiting. README.md is the
guide; this is the reference.

A world names it in its manifest (`"requires": ["market"]`) and spawns a `market` (or its own schema extending it)
in a place: a stall board, an exchange, a broker's slate, a node on a net. The pack names no good and no money. The
market's state says what pays and what it trades:

- `pays` (needed): the name or `kind` of the thing that pays, counted as units (a stack's `count`; a loose thing is 1).
- `goods`: names or kinds it trades, or None (the default) for anything but what pays.
- `tick` (default 1): every price is a whole number of `pays` units, a multiple of `tick`, per one unit of the good.
- `open` (default True): while False nothing new is posted; `shut_why` is the line a refusal gives. Cancel, collect
  and the reads still work.
- `deliver` (default False): False keeps what a waiting order earns in the market until its owner comes to `collect`
  it; True sends it into the owner's hands wherever they are (a net, a bank with runners).
- `anonymous` (default True): trades and the book never name who is behind an order; False, the `traded` event names
  `buyer` and `seller`, and each `filled` names the other side.
- `depth` (default 10): price levels a side of the book shows. `keep` (default 500): trades kept on its tape.

Who can reach a market is the engine's rule (in your hands, beside it, in the next place): a world that trades from
afar puts the market where its traders reach it, a terminal or a device in their hands.

Verbs, done to the market (each says what it needs when refused):
- `bid`: buy. params `good`, `qty` (whole units), `price` (the most you pay a unit). You must hold `qty x price` of
  what pays. It trades at once with offers at or under your price, cheapest first and oldest first at one price, each
  at the offer's own price; the rest waits on the book with its money in escrow. You never trade with your own order.
- `offer`: sell. params `good`, `qty`, `price` (the least you take a unit). You must hold `qty` of the good. It trades
  with bids at or over your price, highest first, each at the bid's price; the rest waits with the goods in escrow.
- `cancel`: take your orders down and get back what they still hold. params `order` (an id from `orders`), or `good`
  for all yours in that good, or neither for all yours here.
- `book`: params `good`: the bids (highest first) and offers (lowest first) as price levels `{price, qty, orders}`,
  the best of each, the spread, the last price and how many trades. Without `good`: one line a good with an open
  order or a trade.
- `trades`: the tape, newest first. params `good`, `page`, `size` (default 20, at most 100); with the count, volume,
  high, low, first, last and volume-weighted mean price of the trades it chose.
- `orders`: your open orders here, and what waits for you to collect.
- `collect`: take what your filled orders earned into your hands (where `deliver` is False).

Escrow. A waiting order is a hidden `market_order` in one hidden `market_vault` under the world's root; what it holds
is its children, so nothing posted can be spent twice, given or stolen while it waits. Its owner (`by`) is in its
secret state. What a filled order earns waits in a hidden `market_due` for that body, until collected. The owner and
authors inspect them all.

Events, on the market, reach 1 unless said:
- `order_placed` {order, good, buys, qty, price, left}: what is left of a new order after it traded.
- `traded` {good, qty, price, buy_order, sell_order, [buyer, seller]}: one match.
- `order_cancelled` {order, good, buys, price, left}.
- `filled`, reach 0 on each side's body: {order, good, buys, qty, price, left, market, item, count, [with]}
  (`item` and `count` are the good and qty, so a ledger's `records` can write it down).

State the pack writes on the market: `last` {good: price} (shown on its card), `seq` and `tape` (secret).
"""

PACK = {"name": "market", "description": "Order books for any goods: bids and offers in escrow, matched by price then time, "
                                         "with trades, a tape and last prices."}

BIG = 600_000  # a verb that walks a whole book: a few thousand orders (the engine's `fuel` on an action)

_PLACE = {"good": "what is traded (its name or kind)", "qty": "how many units, a whole number",
          "price": "per unit, in what the market takes (a whole number, a multiple of its tick)"}


def define(s):
    """The market, its vault, a waiting order and what is due. Idempotent."""
    acts = {
        "bid": {"script": "market_bid", "fuel": BIG, "duration": 5, "params": dict(_PLACE, price="the most you pay a unit"),
                "doc": "Buy: trades with offers at or under your price, the rest waits on the book with your money held"},
        "offer": {"script": "market_offer", "fuel": BIG, "duration": 5, "params": dict(_PLACE, price="the least you take a unit"),
                  "doc": "Sell: trades with bids at or over your price, the rest waits on the book with your goods held"},
        "cancel": {"script": "market_cancel", "fuel": BIG, "duration": 2,
                   "doc": "Take your orders down and get back what they hold",
                   "params": {"order": "an order's id (from orders)", "good": "all yours in this good"}},
        "book": {"script": "market_book", "fuel": BIG, "doc": "The book: bids and offers by price, the spread, the last price",
                 "params": {"good": "one good (none: a line for each)"}},
        "trades": {"script": "market_trades", "fuel": BIG, "doc": "The trades, newest first, with volume and prices",
                   "params": {"good": "one good", "page": "1 first", "size": "trades a page (at most 100)"}},
        "orders": {"script": "market_orders", "fuel": BIG, "doc": "Your open orders here and what waits for you"},
        "collect": {"script": "market_collect", "fuel": BIG, "duration": 2, "doc": "Take what your filled orders earned"},
    }
    s.define_schema("market", extends="thing",
                    doc="A market: order books, escrow, trades (packs/market/pack.py).",
                    state={"portable": False, "pays": None, "goods": None, "tick": 1, "open": True, "shut_why": None,
                           "deliver": False, "anonymous": True, "depth": 10, "keep": 500,
                           "last": {}, "seq": 0, "tape": [], "secret": ["seq", "tape"], "description": "A market."},
                    actions=acts)
    s.define_schema("market_vault", extends="thing", doc="Where the world's markets hold what waits. Nobody walks in.",
                    state={"hidden": True, "portable": False, "description": "The market vault."})
    s.define_schema("market_order", extends="thing", doc="One waiting order; its children are what it holds.",
                    state={"hidden": True, "portable": False, "market": None, "good": None, "buys": True, "price": 0,
                           "qty": 0, "left": 0, "by": None, "n": 0, "t": 0, "secret": ["by"],
                           "description": "An order."})
    s.define_schema("market_due", extends="thing", doc="What one body's filled orders earned, until collected.",
                    state={"hidden": True, "portable": False, "market": None, "by": None, "secret": ["by"],
                           "description": "What is due."})
