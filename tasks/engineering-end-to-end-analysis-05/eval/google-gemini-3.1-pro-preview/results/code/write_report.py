report = """# Distributed PV Hosting Capacity Analysis Report

## Data Cleaning
Raw measurement data for load and available PV generation were subjected to automated cleaning to resolve missing or spurious values before power-flow analysis. Short gaps in the time-series measurements (up to the interpolation limit) were filled using linear interpolation to preserve localized temporal continuity. PV availability series leading or trailing edges lacking valid neighbors were replaced with zero generation to avoid extrapolating spurious available solar power during unmonitored periods (such as night hours). Additionally, any recorded negative real or reactive load values were strictly clipped to zero, as unmodeled generation should not be arbitrarily injected into the system.

## Power-Flow Method
A vectorized backward-forward sweep (BFS) algorithm was used to solve the single-phase equivalent radial AC power flow for all 96 time steps simultaneously. The BFS algorithm leverages the tree-like topology of distribution feeders: the backward sweep sums currents from the terminal nodes up to the substation to determine branch flows, while the forward sweep updates node voltages originating from the substation slack bus voltage down to the leaves. This iterative process continues until the maximum voltage magnitude difference between iterations strictly converges within the specified 1e-10 tolerance.

## Voltage Deviation and Electrical Distance
In radial distribution networks, downstream voltage deviations are directly governed by the accumulated branch impedances and the net power flows along those branches. Due to the predominantly inductive and resistive nature of overhead lines, injecting substantial active power from distributed PV pushes local voltages higher relative to the substation. As the electrical distance (cumulative impedance) from the stiff substation source increases, the network's ability to absorb or provide current without significant voltage drops or rises diminishes. Consequently, the buses located electrically furthest from the substation typically experience the most severe voltage deviations under peak PV generation or peak load conditions.

## Line Loading and Thermal Limits
Line loading is calculated as the ratio of branch current to the physical ampacity of the conductor. When power flows exceed the line's thermal limit, the continuous resistive heating (I^2 R) exceeds the conductor's designed cooling rate, leading to annealing, excessive sag, or even catastrophic physical failure. Exceeding the thermal limit also risks triggering overcurrent protection devices, which can cause widespread outages. Thus, strict enforcement of the thermal limit fraction is a non-negotiable safety and reliability constraint.

## Time-Varying Analysis
A comprehensive hosting capacity analysis necessitates evaluating the system across all time steps because both load and PV generation exhibit strong, non-coincident temporal variations. The most severe network constraints typically manifest during mismatch periods-such as high mid-day solar irradiance coinciding with light feeder loading (exacerbating overvoltage) or peak evening load with zero solar support (driving undervoltage and thermal overloads). Evaluating every time step guarantees that transient, hour-specific violations are systematically captured.

## Nominal Hosting Decision and Binding Constraint
The nominal distributed PV hosting capacity was determined by iteratively increasing the candidate PV scale until grid constraints were breached. At the selected scale, the network safely absorbs the generation across all baseline time steps without breaching voltage or thermal limits. The binding constraint defines the nature of the earliest violation at the next larger candidate scale. The planning implication is that integrating additional PV beyond this scale will cause localized issues matching the binding constraint. Planners must therefore prioritize specific mitigation strategies based on whether the binding constraint is voltage-related or thermal.

## Planning-Focus Locations (Critical Bus and Line)
The critical bus and critical line represent the system's absolute bottlenecks under the selected PV scale. The critical bus experiences the highest voltage magnitude across all simulated time steps, identifying it as the most sensitive node to generation injections and the primary candidate for voltage-mitigation equipment. The critical line bears the highest relative loading fraction, making it the most vulnerable to thermal constraints. By focusing on these specific locations, grid upgrades can be targeted precisely where the structural margins are narrowest.

## Robust Stress-Scenario Decision
While the nominal hosting capacity is computed under standard assumptions, grid planning requires resilience against off-nominal operating conditions. By applying stress scenarios (such as derated thermal ampacity, extreme load fluctuations, or high voltage source conditions), the robust hosting capacity was strictly bounded. The limiting scenario causes the network to violate constraints at higher capacities. This lower robust limit ensures the network remains reliable even under adverse bounds, providing a conservative safety margin for actual interconnection allowances.

## Calibration-Aware Validation Result
A post-decision validation was performed by comparing modeled baseline voltages against field meter measurements. The field measurements were first systematically corrected using laboratory meter calibration data (gain and offset) to eliminate systematic hardware biases. This calibration-aware validation provides critical confidence in the power-flow model's accuracy and topological assumptions. However, it serves solely as post-decision screening evidence of model fidelity; it does not certify an interconnection limit on its own, as it only reflects a single historical baseline state rather than the exhaustive forward-looking envelope.

## Modeled Bus-Level Voltage-Feasibility
The comprehensive voltage_profile.csv artifact provides a fully transparent, timestamped record of every simulated non-slack bus voltage across all candidate PV scales. This exhaustive output provides the modeled bus-level voltage-feasibility evidence, explicitly demonstrating exactly when, where, and by how much the voltage bounds are satisfied or breached.

## Limitations
This analysis inherently relies on the accuracy of the single-phase equivalent radial approximation, which may underrepresent phase unbalances in heavily asymmetrical real-world networks. Furthermore, the analysis uses static ZIP or constant-power load models, which might not perfectly capture the voltage-dependent behavior of modern loads during severe voltage excursions. Finally, the validation assumes the field measurements are perfectly synchronized and that the provided calibration factors accurately capture all non-linear sensor drift.
"""
with open('/home/agent/results/report.md', 'w') as f:
    f.write(report)
