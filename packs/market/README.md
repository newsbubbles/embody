# Market

A pack for order books. A body posts a bid (to buy) or an offer (to sell) on a market. What it puts up is held in
escrow, and the books match each new order with the waiting ones: best price first, and at one price, whoever came
first. Every match is a trade at the price that was waiting. What is left waits on the book until it fills or its
owner takes it down.

`pack.py` is the full reference: every state key, verb, param and event. This file is the guide.

## Start

Name the pack in the world's manifest, and spawn a market where traders reach it. Its state says what pays:

```python
WORLD = {"id": "...", "requires": ["market"]}

def define(s):
    s.define_schema("stall_board", extends="market", doc="The stall board in the square.",
                    state={"pays": "bead", "goods": ["salt", "grain"], "tick": 1})

def populate(s):
    s.spawn("stall_board", square, "Stall Board")
```

The pack names no good and no money. `pays` is the name or `kind` of the thing that pays. `goods` lists what the
market trades, by name or kind; with no `goods` it trades anything but what pays. Names match in any case. A stack
named Rye with `kind: "grain"` sells on a grain book.

## What a trader does

All verbs are done to the market, by a body that can reach it.

| verb | what it does | params |
|---|---|---|
| `bid` | buy: trade with offers at or under the price, the rest waits with its money held | `good`, `qty`, `price` |
| `offer` | sell: trade with bids at or over the price, the rest waits with its goods held | `good`, `qty`, `price` |
| `cancel` | take your orders down and get back what they hold | `order` (an id), or `good`, or neither for all |
| `book` | the book by price level: best bid and offer, spread, last price | `good` (none: a line a good) |
| `trades` | the tape, newest first, with volume, high, low and mean price | `good`, `page`, `size` |
| `orders` | your open orders here, and what waits for you to collect | |
| `collect` | take what your filled orders earned | |

A price is a whole number of what pays, for one unit of the good, and a multiple of the market's `tick`. A bid needs
`qty x price` of what pays in the bidder's hands; an offer needs the goods. A refusal says what was missing and how
much the body holds. Nobody trades with their own order.

## Escrow and delivery

A waiting order is a hidden thing in one hidden vault under the world's root, and what it holds is its children. So
nothing on the book can be spent twice, given away or stolen while it waits. When a waiting order fills, what it
earned waits at the market until its owner comes to `collect` it. With `deliver: True` it goes into the owner's hands
wherever they are instead. That suits a net, or a bank with runners. No unit is made or lost: the tests count every
bead and every grain of salt through a run of trades and cancels.

## Who sees what

- `book` shows price levels: price, quantity and how many orders, never who is behind them.
- `traded` (reach 1 on the market) names the good, the quantity, the price and the two order numbers.
- Each side's body gets a private `filled` (reach 0) with what it traded. It carries `item` and `count`, so a
  ledger's `records` can write it down.
- With `anonymous: False`, `traded` names the buyer and the seller, and each `filled` names the other side.
- The owner and authors inspect every order and what it holds.

## What it does not do yet

Orders that end by themselves after a time, credit, and shares are not in it. A world that needs one asks for it.
