# Crystal supercell registration reproducer

This project exercises periodic structure registration for chemically ordered,
non-diagonal supercells under origin shifts, site permutations, and small
lattice strains.

Run:

```bash
python reproduce.py
```

The command exits zero only when every crystallographically equivalent public
pair matches and reconstructs a complete transformed structure.
