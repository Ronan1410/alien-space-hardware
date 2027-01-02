# Fast Multi-Die FPGA Floorplan Optimization in High-Level Synthesis Using Graph Neural Networks

## The Problem: Physical Bottlenecks in Multi-Die HLS Flows

High-Level Synthesis (HLS) enables hardware designers to explore architectural trade-offs from high-level specifications without manually writing cycle-accurate register-transfer level code. At the same time, multi-die FPGAs provide the logic, memory, and interconnect capacity needed for large hardware accelerators. Yet translating an HLS design onto a multi-die FPGA with a high clock frequency remains notoriously difficult.

The central bottleneck lies in the disconnect between HLS-level decisions and downstream physical implementation. Multi-die FPGAs have non-uniform interconnect structures: routing across die boundaries is significantly more constrained and incurs higher delay than routing within a single die. Even within a die, poor spatial partitioning of compute and memory modules creates localized routing congestion. When routing congestion spikes, signals must take detours, directly degrading critical-path delay and forcing a lower clock frequency.

In conventional workflows, designers optimize floorplan parameters by running iterative physical tool flows—synthesis, placement, and routing—to observe where congestion occurs and adjust constraints accordingly. Because a single physical implementation pass can take hours, running this loop inside an HLS design-space exploration (DSE) framework is intractable. Conversely, fast analytical heuristics based solely on coarse resource counts fail to capture two critical factors: the fine-grained topological structure of the circuit itself, and the spatial interactions between neighboring regions on a multi-die fabric.

## The Approach: Hierarchical Graph Learning Inside the HLS DSE Loop

To bridge the gap between fast HLS exploration and physical layout quality, we can construct a unified design-optimization methodology built around graph neural networks operating across two levels of abstraction:

1. **Circuit-Level Structural Representation:** A Graph Convolutional Network (GCN) encodes the underlying circuit topology—representing transistors as vertices and wires as edges—to extract structural features relevant to design optimization.
2. **Slot-Level Floorplan Quality Prediction:** A Graph Neural Network (GNN) models the multi-die FPGA at the slot level, predicting routing congestion across candidate floorplans without invoking iterative tool flows.
3. **Millisecond-Level HLS Design-Space Exploration:** The HLS DSE framework integrates the GNN-based floorplan quality predictor directly into its inner optimization loop, evaluating floorplan parameters in milliseconds to guide the search toward configurations that yield higher clock frequencies.

Rather than treating circuit topology analysis, congestion estimation, and HLS parameter search as separate stages, this architecture links them into a single pipeline. Structural features extracted from the circuit graph inform slot-level congestion reasoning, and slot-level congestion predictions steer floorplan parameter optimization inside HLS.

## Key Mechanisms: Step by Step

### 1. Extracting Structural Features from Circuit Topology with GCNs

Before evaluating where modules should reside on an FPGA, the framework must capture the structural complexity of the circuit itself. Two designs with identical device counts can exhibit vastly different routing demands depending on how their components are interconnected.

To represent this fine-grained topology, the circuit is modeled as a graph where individual transistors serve as vertices and connecting wires serve as edges. Each vertex carries local attributes describing its role and connectivity within the netlist, while edges encode the physical wiring relationships linking devices together.

A Graph Convolutional Network processes this transistor-and-wire graph through successive neighborhood aggregation steps:

- **Initialization:** Each transistor vertex is assigned an initial feature vector reflecting its local properties and incident wire connections.
- **Graph Convolution:** In each GCN layer, every vertex aggregates feature vectors from its wire-connected neighbors, normalizes the aggregated signals according to local graph degree, and applies a learned linear transformation followed by a non-linear activation. Stacking multiple layers allows each vertex embedding to summarize multi-hop topological patterns, such as fan-out structures, dense local clusters, and cross-module signal paths.
- **Feature Aggregation:** Once node embeddings stabilize across the GCN layers, pooling operations summarize vertex embeddings into compact structural feature vectors for sub-circuits or functional blocks.

Because these structural features depend on the circuit graph rather than a specific physical placement, they provide a rich, reusable descriptor of routing complexity and topological demand for downstream design optimization.

### 2. Predicting Multi-Die Routing Congestion at the FPGA Slot Level

With structural features extracted, the next challenge is predicting how a candidate floorplan will behave physically on a multi-die FPGA. Modeling every individual logic element across multiple dies during DSE would be computationally expensive, while treating the entire FPGA as a single global bucket ignores spatial bottlenecks.

The quality predictor resolves this trade-off by operating at the **FPGA slot level**. The multi-die fabric is partitioned into a structured graph of slots, where:

- **Slot vertices** represent bounded physical regions distributed across the multiple dies of the FPGA.
- **Slot edges** represent spatial adjacency within a die as well as interconnect channels crossing die boundaries.

For any candidate floorplan, each slot vertex is populated with features combining the resource demands of the logic mapped to that slot, the GCN-extracted structural features of the assigned circuit components, and the inter-slot communication volume induced by connections between components placed in different slots.

A GNN then performs message passing over this slot graph:

- Adjacent slots exchange latent state vectors representing local routing pressure, resource density, and directional signal flow.
- Edges spanning die boundaries model the tighter bandwidth constraints of inter-die routing, allowing the network to learn how cross-die traffic amplifies congestion in boundary slots.
- After several message-passing iterations, a readout head maps the updated slot embeddings to predicted routing congestion levels across each slot and across the floorplan as a whole.

Trained offline against ground-truth congestion outcomes from physical tool flows, this slot-level GNN learns the complex relationship between circuit structure, spatial assignment, and routing congestion—completely replacing time-intensive iterative tool-flow runs during exploration.

### 3. Millisecond-Level HLS Design-Space Exploration

The final mechanism integrates the GNN-based floorplan quality predictor directly into the HLS DSE framework to optimize floorplan parameters for clock frequency.

In this closed-loop workflow, the DSE engine explores candidate floorplan configurations—such as how HLS-generated modules are partitioned across dies, assigned to specific FPGA slots, and constrained spatially. Instead of launching full synthesis, placement, and routing for each candidate, the DSE loop executes a lightweight evaluation step:

1. **Candidate Generation:** The DSE search algorithm proposes or mutates a set of floorplan parameters for the target design.
2. **Slot-Graph Update:** The framework maps the design's structural features and inter-module connectivity onto the slot-level FPGA graph according to the candidate parameters.
3. **Millisecond-Level GNN Inference:** A single forward pass of the GNN predicts slot-by-slot routing congestion in milliseconds.
4. **Feedback and Selection:** Because routing congestion is a primary driver of routing detours and critical-path degradation, the DSE engine uses the predicted congestion metrics to rank candidates, prune congested layouts, and iteratively steer floorplan parameters toward regions of the design space that support higher clock frequencies.

Once the millisecond-level search converges on promising floorplan parameters, the designer commits only the top candidates to the full physical implementation flow for final verification and bitstream generation.

## Why This Methodology Works

The effectiveness of this unified approach stems from how its three components complement one another across abstraction levels.

First, **grounding design optimization in transistor-and-wire circuit graphs** ensures that structural complexity is not lost. By using GCNs over a fine-grained circuit topology representation, the framework captures connectivity patterns that directly govern wireability and routing pressure—information that high-level HLS metrics or simple resource totals overlook.

Second, **operating the GNN quality predictor at the FPGA slot level** provides the right spatial granularity for multi-die architectures. Slot-level message passing naturally mirrors the physical propagation of routing congestion: high demand in one slot spills over into neighboring slots, and heavy traffic across die boundaries creates localized bottlenecks. Modeling these spatial dependencies explicitly enables accurate congestion prediction without per-cell physical simulation.

Third, **embedding the GNN predictor inside the HLS DSE loop** transforms physical awareness from a slow post-hoc check into an active optimization driver. Reducing evaluation latency from hours of iterative tool-flow runs to milliseconds per candidate makes it practical to search large floorplan parameter spaces thoroughly. By proactively avoiding congested multi-die mappings during HLS DSE, the resulting designs experience cleaner routing, shorter critical paths, and higher achievable clock frequencies.