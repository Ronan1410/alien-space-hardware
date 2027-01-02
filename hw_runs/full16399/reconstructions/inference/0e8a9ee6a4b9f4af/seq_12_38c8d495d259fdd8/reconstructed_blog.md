# Transient Noise Verification in Sub-Threshold Circuits: Bridging Stochastic Device Dynamics and Scalable Interconnect Reduction

In ultra-low-power sub-threshold CMOS design, the operational margin between logical states can drop to mere tens of millivolts. In this operating regime, the classical assumption of static biasing points fails: thermal noise is no longer an inconsequential additive perturbation. Instead, tiny fluctuations in channel electron occupation alter the instantaneous operating point of the transistor, modulating transconductance and drive strength dynamically in the time domain.

Accurately simulating these effects in large-scale circuits has historically presented a dual bottleneck:

1. **Device Level:** Standard frequency-domain noise analyses assume stationary operating points and fail to capture transient, state-dependent non-linearities in sub-threshold regimes.
2. **Interconnect Level:** Co-simulating stochastic device equations alongside massive parasitic interconnect networks requires Model Order Reduction (MOR). However, classical MOR struggles to simultaneously guarantee passivity, support parametric variations (such as tuning driver sizing or load capacitance), and maintain low computational overhead.

This post outlines a unified methodology that bridges stochastic device physics with modular interconnect reduction. By combining a time-domain stochastic differential equation (SDE) device formulation, a passivity-preserving projection-based parametric MOR, and a rank-one update mechanism for terminal boundaries, this approach enables end-to-end transient noise verification without the prohibitive cost of full-scale SPICE simulations.

---

## 1. The Core Architecture

The methodology decouples the system into two closely interacting domains: the linear, distributed interconnect network and the non-linear, stochastic active sub-threshold devices. 

```
+-----------------------------------------------------------+
| Interconnect Network (Large-Scale Sparse RLC)             |
+-----------------------------------------------------------+
                             │
                             ▼ Projection-based MOR
+-----------------------------------------------------------+
| Parametric Reduced-Order Model (Passive, Krylov-scale)     |
+-----------------------------------------------------------+
                             │
                             ▼ Rank-One Boundary Updates
+-----------------------------------------------------------+
| Dynamically Adjusted Reduced State-Space                  |
| (Varying Driver Resistance R_d and Load Capacitance C_L)  |
+-----------------------------------------------------------+
                             ▲
                             │ Coupled Co-Simulation
                             ▼
+-----------------------------------------------------------+
| Sub-Threshold CMOS SDE Transient Solver                   |
| (State-dependent thermal noise & bias point fluctuations) |
+-----------------------------------------------------------+
```

Rather than treating the reduction and noise analysis as isolated EDA tasks, the framework ensures mathematical compatibility across the boundary: the interconnect reduction guarantees passivity to prevent artificial numerical energy injection into the stochastic solver, while boundary updates allow iterative driver and load tuning without invalidating the reduced subspace.

---

## 2. Key Mechanisms

### A. Sub-Threshold Transient Noise via Stochastic Differential Equations

In the sub-threshold regime, drain current depends exponentially on gate-to-source and surface potential. Consequently, thermal noise is not simply additive white Gaussian noise riding on top of a fixed waveform; microscopic fluctuations in carrier density lead to dynamic fluctuations of the biasing point itself.

The framework casts the sub-threshold device dynamics as a system of Stochastic Differential Equations (SDEs) solved directly in the time domain:

$$\mathrm{d}X(t) = f(X(t), t)\,\mathrm{d}t + g(X(t), t)\,\mathrm{d}W(t)$$

* **Drift Term $f(X(t), t)$:** Represents deterministic charge transport, transient switching, and non-linear device currents governed by sub-threshold conduction physics.
* **Diffusion Term $g(X(t), t)\,\mathrm{d}W(t)$:** Represents the stochastic thermal noise driving forces, driven by a multidimensional Wiener process $W(t)$. Crucially, $g(X(t), t)$ is state-dependent. As small fluctuations in electron occupation occur, the instantaneous transconductance changes, continuously shifting the operating point.

By integrating this system with specialized stochastic numerical integrators, the simulator captures non-equilibrium transient events—such as noise-induced false switching during clock transitions or bit flips during retention states—that frequency-domain analyses miss.

### B. Passivity-Preserving Parametric Model Order Reduction

A stochastic solver coupled to an active linear system is hypersensitive to non-physical poles. If an interconnect reduced-order model (ROM) loses passivity, even infinitesimal stochastic energy can excite unstable modes, blowing up the SDE integrator.

To solve this, the framework uses a projection-based model reduction framework for parametric interconnect models:

1. **State-Space Representation:** The high-dimensional distributed RLC parasitics are represented in descriptor form containing system matrices (capacitance, conductance) parameter-dependent on geometric interconnect features.
2. **Krylov Subspace Projection:** System matrices are projected onto a lower-dimensional subspace spanned by an orthonormal matrix $V$. The projection framework is structured to preserve congruence transformations across the parameter space.
3. **Passivity Enforcement at Nominal Cost:** Standard passivity-enforcement schemes for multi-parameter systems often require costly Hamiltonian matrix bisections or high-order optimization. Here, the projection structure preserves positive realness (passivity) intrinsically across the parameter space, while keeping projection construction complexity strictly comparable to nominal Krylov subspace reduction (e.g., standard Arnoldi or Lanczos processes).

The resulting ROM accurately reflects delay and ringing across parameter variations while guaranteeing that the interconnect can never act as an unphysical energy source.

### C. Rank-One Updates for Dynamic Boundary Conditions

In circuit design, interconnect parasitics remain fixed while driver sizing (which changes effective driver resistance $R_d$) and receiver sizing (which changes load capacitance $C_L$) are adjusted iteratively. Standard MOR workflows require re-reducing the entire parasitic network whenever boundary termination values change—a crippling bottleneck during optimization.

This methodology incorporates a rank-one update mechanism operating directly on the reduced-order models:

1. **Boundary Formulation:** Terminal driver resistances and load capacitances are separated from the internal interconnect topology, appearing as low-rank port perturbations to the reduced system matrices.
2. **Subspace Preservation:** When $R_d$ or $C_L$ are tuned, rather than projecting the modified full-order network from scratch, the framework applies a rank-one perturbation formula directly to the existing reduced matrices.
3. **Low-Cost Matrix Updates:** The reduced-order system is adjusted in $\mathcal{O}(r^2)$ or $\mathcal{O}(r)$ time (where $r$ is the small reduced model order, $r \ll N$) instead of $\mathcal{O}(N)$ or higher for the original $N$-dimensional sparse network.

This decouples the heavy reduction of the interconnect layout from the fast, iterative sizing of active sub-threshold gates.

---

## 3. The Unified Workflow: How It Works Step-by-Step

An implementation of this combined methodology follows an offline-online workflow:

```
[ OFFLINE STAGE: Interconnect Abstraction ]
1. Extract large-scale RLC netlist of interconnect.
2. Construct parametric Krylov projection basis V.
3. Project sparse system to dense, passive, low-order ROM.

[ ONLINE STAGE: Circuit Optimization & Noise Verification ]
4. Assign candidate driver (R_d) and load (C_L) parameters.
5. Apply rank-one updates directly to the reduced state-space matrices.
6. Couple updated linear ROM to non-linear sub-threshold device SDEs.
7. Execute time-domain stochastic integration:
   - Compute drift (deterministic state).
   - Evaluate diffusion (dynamic bias shift from electron fluctuations).
   - Advance transient state with combined deterministic-stochastic stepping.
8. Assess transient noise violations; adjust R_d/C_L and loop to Step 5.
```

---

## 4. Why This Architecture Works

The success of this methodology relies on the complementary mathematical strengths of its three components:

* **Passivity is Essential for SDE Solvers:** Stochastic noise acts as continuous wideband excitation. An ordinary linear model with slight passivity violations might stay numerically stable under smooth, deterministic inputs, but it will immediately diverge when driven by stochastic Wiener increments. The passivity-preserving reduction ensures numerical stability under persistent random excitation.
* **Separation of Scales via Rank-One Updates:** The computational cost of model reduction is dominated by the dimension of the distributed interconnect network ($N \sim 10^5 - 10^7$). Rank-one updating moves driver and load parameters outside this loop. Optimization iterations run against reduced models of size $r \sim 10 - 50$, making multi-run stochastic evaluations computationally feasible.
* **Accuracy in the Sub-Threshold Domain:** Conventional approaches treat noise as an afterthought calculated on static bias points. The SDE framework links non-linear sub-threshold device physics to physical thermal noise transients, capturing non-Gaussian noise distributions and dynamic threshold variations that dictate the reliability of near-threshold computing.

By treating device-level noise, interconnect passivity, and boundary modularity as a single co-designed framework, this methodology provides a practical path to simulating reliability and noise immunity in modern, ultra-low-voltage VLSI design.