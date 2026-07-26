import pandas as pd
import numpy as np

def validate_inputs(buses, lines):
    # Check duplicates
    if buses['bus_id'].duplicated().any():
        return False
    if lines['line_id'].duplicated().any():
        return False
    
    # Check connectivity and tree
    # 1. Number of lines must be (Number of buses - 1) for a tree
    if len(lines) != len(buses) - 1:
        return False
    
    # 2. Build graph and check components
    edges = set(zip(lines['from_bus'], lines['to_bus']))
    # ... we will do this properly
    return True
