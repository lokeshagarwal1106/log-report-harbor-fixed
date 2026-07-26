import pandas as pd
import numpy as np

def prepare_network(buses, lines):
    # Ensure substation is index 0
    substation = buses.loc[buses['bus_type'] == 'slack', 'bus_id'].iloc[0]
    bus_ids = [substation] + list(buses[buses['bus_id'] != substation]['bus_id'])
    bus2idx = {b: i for i, b in enumerate(bus_ids)}
    
    # Map lines
    N = len(bus_ids)
    parents = np.zeros(N, dtype=int)
    Z_line = np.zeros(N, dtype=complex)
    ampacity = np.zeros(N, dtype=float)
    line_ids = [None] * N
    
    # base values
    # Z_base = V_LL^2 / S_3ph = 12.47^2 / 5.0 = 31.10018
    Z_base = 12.47**2 / 5.0
    
    children = {i: [] for i in range(N)}
    
    for _, row in lines.iterrows():
        fb = bus2idx[row['from_bus']]
        tb = bus2idx[row['to_bus']]
        parents[tb] = fb
        children[fb].append(tb)
        
        R = row['r_ohm_per_km'] * row['length_km']
        X = row['x_ohm_per_km'] * row['length_km']
        Z_line[tb] = (R + 1j * X) / Z_base
        ampacity[tb] = row['ampacity_a']
        line_ids[tb] = row['line_id']
        
    # Topological order
    order = [0]
    queue = [0]
    while queue:
        curr = queue.pop(0)
        for c in children[curr]:
            order.append(c)
            queue.append(c)
            
    return bus_ids, bus2idx, line_ids, parents, children, order, Z_line, ampacity

buses = pd.read_csv('/home/agent/data/buses.csv')
lines = pd.read_csv('/home/agent/data/lines.csv')
bus_ids, bus2idx, line_ids, parents, children, order, Z, amp = prepare_network(buses, lines)
print(order)
