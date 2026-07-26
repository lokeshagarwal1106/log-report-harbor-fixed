import numpy as np

def solve_pf(Net_S, Z_line, parents, children, order, slack_V, max_iter, tol):
    N, T = Net_S.shape
    V = np.ones((N, T), dtype=complex) * slack_V
    I_branch = np.zeros((N, T), dtype=complex)
    
    for _ in range(max_iter):
        V_old = V.copy()
        
        # backward
        I_inj = np.conj(Net_S / V)
        I_branch.fill(0)
        for b in reversed(order):
            if b == 0: continue
            I_branch[b] += I_inj[b]
            for c in children[b]:
                I_branch[b] += I_branch[c]
                
        # forward
        for b in order:
            if b == 0: continue
            p = parents[b]
            V[b] = V[p] - I_branch[b] * Z_line[b]
            
        diff = np.max(np.abs(np.abs(V) - np.abs(V_old)))
        if diff <= tol:
            break
            
    return V, I_branch
