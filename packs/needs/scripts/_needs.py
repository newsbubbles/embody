# A body's needs, as a world fills them (packs/needs/pack.py has the hooks). These defaults do nothing: a world with
# needs of its own keeps packs/needs/scripts/_needs.py in its own folder, and every pack that uses("needs") reads it.

def unfit(ctx, who, work):
    return None

def charge(ctx, who, work):
    return False

def after_deed(ctx, who, verb, event):
    return None

def roll_mod(who):
    return 0

def may_rest(who):
    return True

def rested(ctx, who, changes):
    return {}

def rest_lifts(who):
    return True

def wash(ctx, who):
    return None

def lifted(ctx, who, changes):
    return None

def down_verbs():
    return []
