# Scaling Mixed-Precision Compute via Spatial-Tiled Systolic Architectures

As deep learning models continue to evolve, the requirements for hardware accelerators are shifting. The industry is moving away from simple, monolithic precision requirements toward highly optimized, mixed-precision workloads. At the same time, the need for extreme energy efficiency pushes designers toward Compute-in-Memory (CIM) and systolic array architectures. 

However, a fundamental tension exists in hardware design: increasing flexibility (to support mixed-precision) often incurs massive VLSI overhead, and increasing efficiency (through specialized dataflows) often leads to rigid architectures that struggle with runtime management.

We propose a unified architectural methodology that resolves this tension by decoupling computation precision, spatial dataflow, and system orchestration. By integrating a decomposition-based mixed-precision mechanism with a Spatial-Tiled Output Stationary (ST-OS) dataflow, all managed by an Application-Specific Instruction-set Processor (ASIP), we achieve high-throughput, flexible acceleration without the traditional overhead of general-purpose logic.

## The Challenge: The Flexibility-Efficiency Gap

Traditional systolic arrays are often optimized for a single bit-width. When a model requires varying levels of precision, hardware designers typically face two bad choices:
1. **Hardware Redundancy:** Build dedicated circuits for every possible precision, leading to massive area overhead.
2. **Software Emulation:** Use lower-precision hardware to emulate higher precision, which kills throughput and wastes energy.

Furthermore, even if the compute units are efficient, the movement of data across the array often becomes the bottleneck. Standard dataflows may maximize reuse for one type of convolution but fail when the workload characteristics change, leading to underutilized silicon.

## Our Approach: A Three-Layered Architecture

Our methodology addresses these challenges through a layered approach that addresses computation at the primitive level, data movement at the array level, and management at the system level.

### 1. Computation: Mixed-Precision via Decomposition
To avoid the area penalty of designing complex, multi-precision Multiply-and-Accumulate (MAC) units, we utilize a decomposition strategy. Instead of modifying the underlying Compute-in-Memory (CIM) primitives to support various bit-widths, we keep the primitives uniform and low-precision.

Higher-precision integer MAC operations are decomposed into multiple, uniform-precision partial MACs. By performing these partial computations using the existing, highly efficient CIM primitives, we can reconstruct the high-precision result through a series of additions. This allows the hardware to remain extremely lean at the circuit level while providing the mathematical flexibility required by modern, mixed-precision neural networks.

### 2. Dataflow: Spatial-Tiled Output Stationary (ST-OS)
Efficiently executing these decomposed partial MACs requires a dataflow that maximizes the utility of the systolic array. We implement a Spatial-Tiled Output Stationary (ST-OS) strategy.

In a standard output-stationary approach, the goal is to keep the partial sums in place to minimize movement. We extend this by utilizing a spatial tiling mechanism: we map independent convolutions directly to the rows of the systolic array. This spatial mapping serves two purposes:
* **Resource Utilization:** It ensures that even when workloads are partitioned or decomposed into partial operations, the array rows remain active.
* **Data Reuse:** By tiling the output spatially, we maximize the reuse of input features and weights across the array, significantly reducing the energy spent on data movement while keeping VLSI overhead minimal.

The ST-OS dataflow provides the structural "skeleton" that allows the decomposed partial MACs to be processed in parallel across the array rows without requiring complex, global routing.

### 3. Management: The ASIP CoreManager
A sophisticated dataflow and a decomposed precision model require intelligent orchestration. A purely hardwired ASIC controller would be too rigid to handle the complexities of tiling and precision switching, while a standard RISC processor would be too slow and energy-intensive to manage high-speed hardware dataflows.

To bridge this gap, we implement an Application-Specific Instruction-set Processor (ASIP) as a runtime management unit, which we call the **CoreManager**. 

The CoreManager acts as the brain of the accelerator. It provides the software flexibility of a RISC-style processor—allowing developers to program complex tiling patterns and precision schedules—while maintaining the performance of an ASIC through a specialized instruction set tailored to the ST-OS dataflow. The CoreManager handles the high-level scheduling: it determines how to decompose a specific layer's precision, how to tile those operations across the array rows, and how to manage the movement of data to keep the ST-OS pipeline full.

## Why It Works: The Synergy of Components

The strength of this methodology lies in the interaction between its three components:

* **The Decomposition** provides the *capability* for mixed-precision without the *cost* of complex circuits.
* **The ST-OS Dataflow** provides the *efficiency* to execute those decomposed operations by mapping them spatially and maximizing reuse.
* **The ASIP CoreManager** provides the *intelligence* to coordinate these two, ensuring that the hardware is always operating at its peak utilization regardless of the precision or convolution shape.

By decoupling these three concerns, we create an architecture that is efficient at the circuit level (via uniform CIM primitives), efficient at the array level (via ST-OS), and efficient at the system level (via the ASIP CoreManager). This unified approach allows for a high-performance accelerator that can adapt to the rapidly changing landscape of deep learning workloads.