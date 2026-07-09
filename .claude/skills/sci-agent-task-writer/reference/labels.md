# Secondary labels (task.toml [metadata].tags)

Every task carries secondary labels as `tags` in task.toml [metadata], across five taxonomies describing the capabilities it exercises. The domain and task type are separate task.toml fields fixed at claim time, not labels.

Rules:

- At least one label from **each** taxonomy; typical tasks carry two or three per taxonomy.
- Choose labels that match what the task actually tests — a label reviewer independently re-labels the task and reconciles disagreements.

## Cognitive (COG)

| Code | Capability |
| --- | --- |
| COG-01 | Domain Knowledge Understanding |
| COG-02 | Problem Decomposition |
| COG-03 | Hypothesis Generation |
| COG-04 | Causal Reasoning |
| COG-05 | Mathematical Modeling |
| COG-06 | Result Interpretation |
| COG-07 | Uncertainty Quantification |

## Tool (TOOL)

| Code | Capability |
| --- | --- |
| TOOL-01 | CLI Tool Usage |
| TOOL-02 | Python Scientific Computing |
| TOOL-03 | R Statistical Analysis |
| TOOL-04 | Database Querying |
| TOOL-05 | API Calls |
| TOOL-06 | Visualization Tools |
| TOOL-07 | Version Control |
| TOOL-08 | Environment Management |

## Data (DATA)

| Code | Capability |
| --- | --- |
| DATA-01 | Data Cleaning |
| DATA-02 | Feature Engineering |
| DATA-03 | Multi-table Joins |
| DATA-04 | Time Series Processing |
| DATA-05 | Multimodal Fusion |
| DATA-06 | Big Data Processing |

## Interaction (INT)

| Code | Capability |
| --- | --- |
| INT-01 | Error Diagnosis |
| INT-02 | Iterative Optimization |
| INT-03 | Resource Management |
| INT-04 | Human-in-the-loop |
| INT-05 | Long-horizon Planning |

## Task Characteristic (TSK)

| Code | Capability |
| --- | --- |
| TSK-01 | Deterministic Task |
| TSK-02 | Open-ended Problem |
| TSK-03 | Resource-constrained |
| TSK-04 | Multimodal Input |
| TSK-05 | Real-time Data |
| TSK-06 | Reproducibility Requirement |

## SCI domain codes (for the task.toml domain field)

SCI-01 Bioinformatics · SCI-02 Scientific Computation · SCI-03 Chemistry · SCI-04 Materials Science · SCI-05 Data Science · SCI-06 Physics Simulation · SCI-07 Literature Research · SCI-08 Biology Expansion · SCI-09 Physics Expansion · SCI-10 CS Expansion · SCI-11 Mathematics · SCI-12 Engineering
