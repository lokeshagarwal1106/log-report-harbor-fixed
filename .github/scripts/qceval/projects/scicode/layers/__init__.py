"""SciCode's QC layers (the project's checks). Importing this package registers
them; the qceval engine runs whatever is registered. Wired via
manifest.layer_modules = ["projects.scicode.layers"].

Files are grouped by stage/phase:
  static       — pre-Harbor static checks (no services)
  llm_judges   — pre-Harbor LLM-judge layers
  execution    — pre-Harbor docker + harness layers (build, oracle, determinism, refusal)
  post         — post-Harbor run-grid checks
  corpus       — cross-task checks
  scicode_checks — scicode-specific static environment check
  tasktype     — deterministic per-task-type static layers (one per task type)
"""
from . import static, llm_judges, execution, post, corpus, scicode_checks, tasktype  # noqa: F401
