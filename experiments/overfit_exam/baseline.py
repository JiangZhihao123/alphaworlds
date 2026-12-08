import numpy as np


def decide(stats):
    best = int(np.argmax(np.abs(stats[:,0])))
    value = float(stats[best,0])
    return best, (1 if value>=0 else -1), abs(value)>=3., "Largest absolute backtest score; declare at 3."
