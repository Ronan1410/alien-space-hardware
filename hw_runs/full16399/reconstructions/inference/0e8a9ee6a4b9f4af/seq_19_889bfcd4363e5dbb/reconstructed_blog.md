# Architectural Synthesis: Co-Designing Large-Window OoO Execution, Dynamic SCL Decoding, and In-Memory Computing

Modern high-performance processing systems face a multi-front challenge. As workloads demand both complex out-of-order instruction scheduling and high-throughput domain-specific acceleration, hardware architectures must balance instruction-level parallelism, latency, power efficiency, and data movement bottlenecks. 

To address these demands simultaneously, we synthesize a unified system framework that combines three tightly coupled architectural innovations:
1. **A Scalable Register Management Architecture** for large-window out-of-order (OoO) host processing.
2. **A Multimode Successive Cancellation List (MM-SCL) Decoder Architecture** for dynamically configurable signal decoding.
3. **System-Level Processing-Using-Memory (PuM) Integration Mechanisms** to eliminate data movement bottlenecks while maintaining memory coherence across heterogeneous components.

Here, we outline how these three mechanisms interact as a cohesive methodology to achieve balanced execution, high throughput, and system-wide consistency.

---

## System Overview & Core Problem

Traditional heterogeneous systems decouple the control pipeline, specialized accelerators, and memory subsystems. This separation introduces severe bottlenecks:
* **Host Control Bottleneck:** Expanding the instruction window of OoO processors to hide memory latency overwhelms traditional register files, making register allocation, renaming, and release prohibitively complex.
* **Rigid Acceleration:** Dedicated forward error-correction or decoding accelerators often fail to adapt dynamically to changing runtime requirements—forcing a static choice between throughput and error-correction quality.
* **Data Movement Bottleneck:** Transferring massive datasets between main memory, host register files, and specialized accelerators degrades energy efficiency and introduces memory-stalls.

Our unified architecture solves these interdependent challenges by co-designing the host OoO pipeline, dynamic accelerator blocks, and near-data computation mechanisms into a single coherent system.

```
+-----------------------------------------------------------------------+
|                       Unified System Architecture                     |
|                                                                       |
|  +-----------------------------------------------------------------+  |
|  |                 Large-Window OoO Core                           |  |
|  |  +-----------------------------------------------------------+  |  |
|  |  | Scalable Register Management Architecture                  |  |  |
|  |  | (Streamlined Allocation, Renaming, and Release)           |  |  |
|  |  +-----------------------------------------------------------+  |  |
|  +-----------------------------------------------------------------+  |
|                                  |                                    |
|               Shared Coherent Memory System / Interface               |
|            (System-Level Alignment, Allocation, Coherence)            |
|                   /                               \                   |
|  +------------------------------+   +------------------------------+  |
|  | Processing-Using-Memory      |   | Multimode SCL Decoder        |  |
|  | (PuM) Execution Subsystem    |   | (MM-SCL) Acceleration Unit   |  |
|  |                              |   | - High-Parallel / Small-List |  |
|  |                              |   | - Serial / Large-List        |  |
|  +------------------------------+   +------------------------------+  |
+-----------------------------------------------------------------------+
```

---

## Detailed Component Mechanisms

### 1. Scalable Register Management for Large-Window OoO Execution

To sustain maximum instruction-level parallelism, the host OoO core must look far ahead into the instruction stream. However, larger instruction windows require significantly larger physical register files, which quickly become hardware bottlenecks in terms of allocation complexity, renaming table latency, and resource deallocation.

**Mechanism:**
* **Simplified Allocation & Renaming:** The architecture implements a scalable structure that streamlines map table lookups and physical register allocation. Instead of relying on monolithic, highly multiported structures, the register management unit abstracts allocation into modular lookup paths, reducing critical path delay during instruction decode and dispatch.
* **Efficient Register Release:** Physical register release is decoupled from strict sequential commit queues where possible. Tracking structures explicitly monitor register dependency lifecycles, enabling rapid register reclamation and preventing pool starvation during large-window execution.
* **System Integration:** By reducing register management overhead, the OoO core can smoothly maintain a deep context window. This capability is critical for asynchronously dispatching tasks to both the near-memory subsystem and external specialized decoders without stalling the pipeline.

---

### 2. Multimode (MM) SCL Decoder Architecture

Domain-specific processing demands adaptability. In modern communication and error-correction pipelines, operating conditions vary drastically: some scenarios demand maximum throughput and minimal latency, while others prioritize strict error-correction accuracy under low signal-to-noise ratios.

**Mechanism:**
* **Configurable Hardware Decoder Modes:** The MM-SCL decoder features dynamic mode-switching logic supporting two operational paradigms:
  1. *High-Parallelism / Small-List-Size Mode:* Optimized for throughput-sensitive applications. By evaluating candidate paths in parallel over a constrained list size, the decoder maximizes stream processing rates and minimizes per-bit decoding latency.
  2. *Serial / Large-List-Size Mode:* Optimized for performance-critical, low-SNR scenarios. The decoder switches to a wider list search, trading off parallel execution speed to achieve higher error-correction performance.
* **Dynamic Trade-off Control:** The MM-SCL engine exposes direct control configuration registers mapped into the host system. The system can dynamically adjust the list size and parallelism mode on a per-frame or per-packet basis based on current channel metrics or processing budgets.

---

### 3. System-Level Integration of Processing-Using-Memory (PuM)

While the OoO pipeline manages host control logic and the MM-SCL decoder handles targeted decoding streams, memory-bound data structures are offloaded to a Processing-Using-Memory (PuM) subsystem within the hardware prototype. Implementing PuM requires addressing deep hardware-level integration challenges.

**Mechanism:**
* **Memory Allocation & Alignment:** To execute operations directly inside memory structures, data operands must be precisely aligned with the microarchitectural array layout (e.g., bitline and wordline organization). The system includes specialized memory allocation routines that enforce physical data alignment during memory mapping, ensuring PuM primitives can operate on memory vectors without cross-array re-alignment overhead.
* **Memory Coherence Infrastructure:** Integrating PuM alongside an OoO core with a large register file introduces severe cache and register coherence challenges. The prototype incorporates hardware coherence mechanisms that track array-level PuM modifications. When memory-bound computations alter memory state directly inside the storage array, dirty bits and invalidate messages are propagated through the memory hierarchy, ensuring that both the host OoO pipeline (and its physical registers) and the MM-SCL decoder always operate on consistent data views.

---

## Architectural Interaction & Execution Flow

The power of this methodology lies in how these three components operate together within a single prototype workflow:

1. **Instruction Dispatch and Context Tracking:** The host OoO processor fetches and dispatches complex data processing routines. The *scalable register management architecture* ensures that the deep instruction window stays active without bottlenecking physical register allocation or stalling on register release.
2. **Task Partitioning & Near-Memory Offload:** 
   * Memory-intensive operations (such as bulk data vector transformations) are mapped directly to the PuM engine. The system’s *memory allocation and alignment mechanisms* lay out data to match PuM hardware arrays, while the *coherence infrastructure* guarantees data consistency across host caches and memory structures.
3. **Dynamic Accelerated Decoding:** 
   * When processing streams require forward error correction or channel decoding, data is routed to the *MM-SCL decoder*. 
   * If the host pipeline detects high data rates with clean conditions, it configures the MM-SCL unit into its high-parallelism/small-list mode for high throughput.
   * If data integrity drops, the system dynamically switches the MM-SCL unit into serial/large-list mode, leveraging deep list exploration to restore signal accuracy.
4. **Completion and Register Reclamation:** As PuM operations complete and MM-SCL results are written back into coherent shared memory, the host OoO engine efficiently releases physical register mapping slots via its streamlined management logic, keeping hardware resources free for continuous execution.

---

## Why This Approach Works

By integrating these three distinct hardware paradigms, the proposed methodology overcomes several fundamental hardware limits:

* **Balanced Control and Data Movement:** The host processor maintains high control flow flexibility through large-window OoO execution, but avoids memory wall penalties by offloading bulk computational patterns to PuM.
* **Coherent Integration:** System-level memory allocation, alignment, and coherence resolve the integration barrier that historically prevented PuM prototypes from residing alongside complex out-of-order execution pipelines.
* **Adaptive Compute Efficiency:** The MM-SCL decoder prevents hardware over-provisioning. Instead of building separate circuits for high-throughput and high-accuracy decoding, the single reconfigurable MM-SCL block adapts its latency, throughput, and error-correction performance to match runtime constraints.

Together, these mechanisms form a unified methodology for scalable, high-throughput, and energy-efficient hardware platform design.