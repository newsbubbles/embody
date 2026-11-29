use("market")
# Sell: packs/market/pack.py. It trades with bids at or over the price; the rest waits with its goods held.

def check(ctx):
    return usable(ctx) or place_why(ctx, False) or True

def apply(ctx):
    return place(ctx, False)
