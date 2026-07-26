import numpy as np

# Let N_buses = 4, N_time = 2
# 0: substation, 1: bus_01, 2: bus_02, 3: bus_03
# parents = {1:0, 2:1, 3:1}
order = [0, 1, 2, 3]
children = {0: [1], 1: [2, 3], 2: [], 3: []}
parent_arr = [0, 0, 1, 1] # parent index for each bus 
# wait, mapping from bus_idx to parent_bus_idx
parent_map = {1:0, 2:1, 3:1}

Z_line = {1: 0.1+0.1j, 2: 0.2+0.1j, 3: 0.3+0.2j} # impedance from parent to node

Net_S = np.zeros((4, 2), dtype=complex)
Net_S[1] = [0.01+0.005j, 0.02+0.01j]
Net_S[2] = [0.02+0.01j,  0.03+0.015j]
Net_S[3] = [0.03+0.015j, 0.04+0.02j]

V = np.ones((4, 2), dtype=complex) * 1.025
I_branch = np.zeros((4, 2), dtype=complex) # I_branch[i] is current on branch parent(i)->i

for _ in range(20):
    V_old = V.copy()
    
    # Backward sweep
    I_inj = np.conj(Net_S / V)
    I_branch.fill(0)
    for b in reversed(order):
        if b == 0: continue
        I_branch[b] += I_inj[b]
        # add children
        for c in children[b]:
            I_branch[b] += I_branch[c]
            
    # Forward sweep
    for b in order:
        if b == 0: continue
        p = parent_map[b]
        V[b] = V[p] - I_branch[b] * Z_line[b]
        
    diff = np.max(np.abs(np.abs(V) - np.abs(V_old)))
    if diff < 1e-10:
        break
        
print(V)
print(I_branch)
