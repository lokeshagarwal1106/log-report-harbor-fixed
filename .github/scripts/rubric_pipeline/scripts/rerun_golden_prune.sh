#!/usr/bin/env bash
set -euo pipefail

# scripts/ -> rubric_pipeline/ -> git repo root (where .env and tasks_0/ live).
cd "$(dirname "$0")/../.."

export $(grep -v "^#" .env | xargs)
source .venv/bin/activate

MAX_PARALLEL="${1:-4}"

RESUME_TASKS=(
    T513__density_difference_natural_orbitals
    T654__PHYS-TOOL-2026-003
    T704__d3lm_bidirectional_decoy_diagnostic
    T639__human-llm_collaborative_feature_engineering
    T618__regime_conditioned_bayesian_optimization
    T613__mhc-residual-block
    T662__mc_neutron_slab_transport
    T766__hyper_dfs_dynamic_feature_selection
    T792__stack_sorting_tableau_enumeration
    T940__graphrag_dynamic_traversal_synthesis
    T511__BIO-E2E-2026-002
    T607__binomial_push_confidence_intervals
    T626__dynamic_bayesian_regression_quantile_synthesis
    T493__nonconvex_robust_matrix_completion
    T528__diffusion_bridges_trajectory
    T648__compton_bound_incoherent
    T697__scrna_pipeline_marker_gene_diagnosis
    T708__calcium_lvm_observation_model_comparison
    T737__bao_distance_scale
    T647__ringdyn_chromaticity_diagnosis
    T664__openmc_coupled_thermal_feedback
    T666__mcdc_reproducibility_regression
)

FULL_TASKS=(
    T504__Splice_Isoform_Modifier
    T570__MATSCI-E2E-2026-001
)

echo "=== Resuming from artifact_grounding: ${#RESUME_TASKS[@]} tasks ==="
echo "=== Full pipeline: ${#FULL_TASKS[@]} tasks ==="
echo "=== Parallelism: $MAX_PARALLEL ==="

run_task() {
    local task="$1"
    local mode="$2"
    local task_dir="tasks_0/$task"

    if [ ! -d "$task_dir" ]; then
        echo "[SKIP] $task: task_dir not found"
        return
    fi

    if [ "$mode" = "resume" ]; then
        echo "[START] $task (resume from artifact_grounding)"
        PYTHONPATH=rubric_pipeline python3 -m rubric_pipeline "$task_dir" --resume-from artifact_grounding 2>&1 | tail -5
    else
        echo "[START] $task (full pipeline)"
        PYTHONPATH=rubric_pipeline python3 -m rubric_pipeline "$task_dir" 2>&1 | tail -5
    fi

    echo "[DONE] $task"
}

export -f run_task

for t in "${RESUME_TASKS[@]}"; do
    echo "resume $t"
done | xargs -P "$MAX_PARALLEL" -I {} bash -c 'run_task $(echo {} | cut -d" " -f2) resume'

for t in "${FULL_TASKS[@]}"; do
    echo "full $t"
done | xargs -P "$MAX_PARALLEL" -I {} bash -c 'run_task $(echo {} | cut -d" " -f2) full'

echo "=== All done ==="
