def find_best_path(edges, source_id, target_id, max_edges):
    G = nx.DiGraph()
    for e in edges:
        if e["admissible"]:
            G.add_edge(e["parent"], e["child"], cost=e["cost"])
            
    if source_id not in G or target_id not in G:
        return None
        
    paths = list(nx.all_simple_paths(G, source_id, target_id, cutoff=max_edges))
    if not paths:
        return None
        
    path_info = []
    for p in paths:
        path_edges = []
        max_cost = -1.0
        tot_cost = 0.0
        bottleneck = None
        for i in range(len(p)-1):
            u = p[i]
            v = p[i+1]
            c = G.edges[u,v]['cost']
            tot_cost += c
            # "bottleneck_edge is the first route edge attaining the largest unrounded edge cost."
            if c > max_cost: # strict > to keep the first one
                max_cost = c
                bottleneck = [u, v]
        path_info.append({
            "sequence": p,
            "max_cost": max_cost,
            "tot_cost": tot_cost,
            "num_edges": len(p)-1,
            "bottleneck": bottleneck
        })
        
    # rank by (largest_edge_cost, total_edge_cost, number_of_edges, node_id_sequence)
    path_info.sort(key=lambda x: (x["max_cost"], x["tot_cost"], x["num_edges"], x["sequence"]))
    return path_info[0]
