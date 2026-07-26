import pandas as pd
import numpy as np

def build_topology(parents):
    # children mapping
    children = {}
    for c, p in parents.items():
        children.setdefault(p, []).append(c)
        
    # topological sort
    # root has no parent
    root = list(set(parents.values()) - set(parents.keys()))[0]
    
    order = [root]
    queue = [root]
    while queue:
        curr = queue.pop(0)
        for c in children.get(curr, []):
            order.append(c)
            queue.append(c)
            
    return order, children, root

# mock
parents = {'bus_01': 'substation', 'bus_02': 'bus_01', 'bus_03': 'bus_01'}
order, children, root = build_topology(parents)
print(order)
