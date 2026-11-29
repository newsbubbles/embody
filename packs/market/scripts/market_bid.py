use("market")
# Buy: packs/market/pack.py. It trades with offers at or under the price; the rest waits with its money held.

def check(ctx):
    return usable(ctx) or place_why(ctx, True) or True

def apply(ctx):
    return place(ctx, True)
