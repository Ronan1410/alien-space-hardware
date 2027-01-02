# Bridging Modular Acceleration and Memory Hierarchies: A Unified HW/SW Co-Design Methodology

In modern embedded systems, hardware acceleration is no longer a luxury reserved for isolated compute blocks; it is the primary vehicle for sustaining performance under strict energy and area budgets. Look-Up Table (LUT)-based reconfigurable accelerators are especially attractive in these environments due to their flexible, domain-customizable logic fabrics. However, these accelerators frequently collide with a familiar roadblock: the memory wall. 

LUT-based compute engines can saturate memory interfaces with fine-grained or bursty data access patterns. While high-performance processors typically rely on hardware-managed cache hierarchies to mask latency, embedded targets increasingly favor Software-Managed Scratchpad Memories (SPMs) and multi-tiered memory topologies to eliminate cache overheads and achieve predictable latency. Yet, optimizing data movement across non-uniform, software-managed memory tiers while simultaneously supporting modular, reusable IP design remains an open challenge.

To resolve this challenge, an end-to-end methodology must bridge the gap between design-time intellectual property (IP) composition and runtime memory orchestration. By pairing an object-oriented design repository with a three-phase scratchpad allocation pipeline and a coordinated memory-tier scheduling engine, we can construct an integrated co-design framework that systematically mitigates the capacity and latency bottlenecks of LUT-based acceleration.

---

## The Co-Design Challenge: From Reusable Blocks to Data Orchestration

Embedded systems developers face a fundamental tension between modularity and memory efficiency:

1. **Compositional Overhead:** Designers need to compose heterogeneous platforms rapidly using pre-verified hardware and software blocks. However, hardware accelerators and their associated driver/software stacks carry distinct memory requirements, access strides, and latency tolerances.
2. **Deterministic SPM Allocation:** Scratchpad memories lack hardware controllers to dynamically fetch missing lines. The compiler or system software must explicitly manage residency, requiring deep static and dynamic locality analysis.
3. **Accelerator-Memory Mismatch:** LUT-based reconfigurable datapaths excel at pipeline-parallel and bit-level operations, but their efficiency plummets when stalled waiting for deep memory transactions or when constrained by limited on-chip SRAM capacity.

Solving these issues in isolation produces suboptimal compromises: an advanced memory scheduler cannot realize its potential if the software locality is fundamentally broken, and modular design fails if reusable blocks cannot expose their memory behavior to the compilation toolchain.

---

## Architectural Framework and Methodology

The synthesized methodology unifies design composition, compilation-level locality optimization, and runtime execution into a continuous pipeline.

```
+-------------------------------------------------------------+
|    Object-Oriented Design Environment & Module Database      |
|  - Encapsulated HW Modules (LUT Accelerators, Controllers)   |
|  - Encapsulated SW Modules (Routines, Kernel Drivers)       |
|  - Relational Metadata: Latencies, Footprints, Locality     |
+------------------------------+------------------------------+
                               |
                               v
+-------------------------------------------------------------+
|          Three-Phase Scratchpad Memory (SPM) Flow           |
|  Phase 1: Application Locality Improvement (Transformations)|
|  Phase 2: Algorithmic Locality Extraction (Optimization)    |
|  Phase 3: Runtime SPM Management (Dynamic Partition/Swap)   |
+------------------------------+------------------------------+
                               |
                               v
+-------------------------------------------------------------+
|     System-Level Tiering and Cross-Tier Data Scheduling     |
|  - Multi-tier Orchestration (Registers <-> SPM <-> Deeper)   |
|  - Capacity & Latency Overhead Mitigation for LUT Fabric    |
+-------------------------------------------------------------+
```

### 1. Object-Oriented Database Architecture for Design Reuse

At the foundation of this methodology is an embedded design environment organized around an object-oriented database architecture. Rather than treating hardware modules (e.g., LUT-based acceleration kernels, memory controllers) and software routines (e.g., runtime libraries, kernel tasks) as disjoint files, the system models them as structured objects.

Each design entity inherits core attributes:
- **Interface Definitions:** Communication protocols, bus widths, and control signals.
- **Resource Footprints:** Logic cell utilization, LUT counts, and local buffer sizes.
- **Memory Access Profiles:** Data-reuse characteristics, streaming behaviors, stride patterns, and latency tolerances.

By organizing reusable components through class hierarchies and inheritance, the database enables structural queries based on functional and memory requirements. For instance, a high-level application task can query the database for an accelerator object that matches specific throughput constraints, automatically retrieving both the LUT configuration bitstream and its companion software drivers. Crucially, the metadata attached to these objects provides the upstream compiler with the analytical inputs required to schedule data transfers without manual re-characterization.

### 2. Three-Phase Software Methodology for Scratchpad Allocation

Once hardware and software modules are composed from the database, the framework targets the system's scratchpad memory. Because SPMs must be entirely orchestrated by software, data placement cannot be an afterthought. The methodology deploys a three-phase software approach:

- **Phase 1: Application Locality Improvement**  
  Before determining what enters the SPM, the application code undergoes source- and intermediate-level transformations to reshape data access trajectories. Loop transformations (such as tiling, interchange, and skewing) and data-structure re-alignments maximize temporal and spatial reuse. This phase actively concentrates references into localized access windows, lowering the total working-set pressure.

- **Phase 2: Locality Extraction via Optimization Algorithms**  
  With locality structurally enhanced, an optimization algorithm analyzes the program’s control-flow and memory access graphs. This algorithm identifies candidate variables, arrays, and execution segments with high reuse factors, weighing the cost of migrating them into the SPM against the execution penalties of leaving them in slower memory tiers. The optimization algorithm then generates a mathematically optimized allocation plan that determines static partition boundaries and assigns memory blocks to the SPM space.

- **Phase 3: Runtime Management of SPM Contents**  
  Not all memory requirements can be permanently accommodated in a fixed SPM footprint. In this final phase, dynamic management routines handle live variable promotion, demotion, and buffer swapping during execution. The generated software emits lightweight management directives that coordinate transfers into and out of the SPM just in time for accelerator consumption, preventing buffer overflow while keeping SPM utilization near capacity throughout execution.

### 3. System-Level Tiering and Scheduling for LUT Acceleration

The optimized SPM allocations must operate in synergy with the physical memory tiers and the reconfigurable logic fabric. LUT-based accelerators typically experience throughput bottlenecks whenever fine-grained or non-contiguous data transfers cause pipeline bubbles.

To address this, the methodology applies a system-level tiering and scheduling strategy:
- **Tier-Aware Data Classification:** The memory space is abstracted into explicit tiers based on latency and capacity—ranging from local accelerator registers and internal buffers, through on-chip SPM, to deeper intermediate buffers or main memory.
- **Pipelined Scheduling Across Tiers:** The scheduler models the execution phases of the LUT accelerator alongside the transfer bandwidth of intermediate tiers. Data movement between deep storage and the SPM is double-buffered and scheduled concurrently with ongoing LUT computations.
- **Overhead Mitigation:** By prefetching future execution blocks into the SPM while streaming completed outputs back to lower tiers, the scheduler hides the latency penalties of high-latency storage. Furthermore, because data is scheduled based on access urgency and accelerator compute cycles, the limited capacity of the LUT fabric's on-chip buffers does not cause artificial bottlenecks.

---

## Concrete Execution Flow: How the Components Interact

To see the unified methodology in practice, consider the execution path of a high-throughput kernel:

1. **Retrieval & Binding:** The embedded design environment queries the object-oriented database, binding an optimized LUT-based computation module with its corresponding software driver. The database exposes the module's latency characteristics and transfer models to the compiler.
2. **Locality Restructuring:** The software compiler runs Phase 1 of the SPM methodology, tiling the kernel loops to align with the database-reported bandwidth limits.
3. **Allocation Optimization:** Phase 2 applies the optimization algorithm across the restructured code, determining which arrays reside permanently in SPM and which must be dynamically cycled.
4. **Execution Scheduling:** The system-level scheduler combines the SPM allocation schedule with the hardware accelerator's operational states. It generates DMA commands and sync primitives that coordinate transfers across the memory tiers.
5. **Runtime Coordination:** During execution, Phase 3 routines and the tiering strategy fire concurrently: as the LUT engine processes data set $N$ inside the SPM, data set $N+1$ is staged from deep tiers into an adjacent SPM partition, and data set $N-1$ is flushed.

---

## Why the Integrated Approach Works

The power of this methodology lies in its vertical cohesion. 

First, isolating the memory behaviors inside an **object-oriented module database** eliminates ad-hoc re-characterization. Designers can treat accelerated functions as interchangeable, self-describing components that communicate their memory needs directly to the toolchain.

Second, the **three-phase SPM allocation** avoids common pitfalls of static-only or dynamic-only SPM strategies. Transforming code for locality *before* solving the allocation problem fundamentally shrinks the optimization search space, while the subsequent extraction algorithm guarantees that limited SPM capacity is assigned only to high-payoff access streams. Runtime management handles the residual dynamism without burdening hardware with complex caching logic.

Third, coupling the SPM plan with **system-level tiering and scheduling** solves the specific operational friction of LUT-based accelerators. By matching software memory transfers to the operational cycles of reconfigurable logic, data is delivered just when the accelerator fabric requires it. Capacity limits in fast storage are effectively masked by timely staging from deeper tiers.

By unifying design capture, software-driven locality optimization, and multi-tier scheduling, this methodology turns memory management from an architectural hurdle into a deterministic, automated pipeline for embedded accelerators.