# Co-Designing Processing-In-Memory Hardware, Simulation, and Scheduling for Neural Network Training

Deep neural network (DNN) training remains heavily bottlenecked by memory bandwidth, particularly during data-intensive phases like parameter updates. Processing-In-Memory (PIM) architectures mitigate this issue by performing computations directly inside memory modules, eliminating the energy and latency overheads of transferring large volumes of data across system buses. 

However, realizing an effective PIM solution requires addressing challenges across multiple layers of the hardware-software stack:
1. Building hardware that integrates smoothly into current system standards without breaking protocols.
2. Constructing flexible modeling tools to simulate and evaluate customizable hardware configurations.
3. Formulating optimization techniques to map workloads efficiently onto PIM resources.

Here, we present a full-stack PIM methodology that addresses all three challenges through an integrated system architecture, an extensible modeling structure, and a scheduling optimization framework.

---

## 1. Protocol-Compatible PIM Architecture leveraging Bank-Group Parallelism

A central challenge in PIM deployment is maintaining compatibility with commodity memory infrastructure. Replacing existing memory protocols entirely introduces prohibitive re-design costs for host controllers and interconnects.

To address this, the hardware architecture extends standard DDR4 SDRAM while fully preserving its protocol interfaces. Rather than disrupting host-side operations, the architecture targets the **parameter update phase** of DNN training, where memory bandwidth demands are particularly severe due to element-wise operations on large parameter tensors.

```
       DDR4 SDRAM Protocol-Compatible Interface
                          │
       ┌──────────────────┴──────────────────┐
       │         Bank-Group Controller       │
       └─────┬─────────────────────────┬─────┘
             │                         │
     ┌───────▼───────┐         ┌───────▼───────┐
     │ Bank Group 0  │         │ Bank Group 1  │
     │ ┌───────────┐ │         │ ┌───────────┐ │
     │ │PIM Compute│ │         │ │PIM Compute│ │
     │ └───────────┘ │         │ └───────────┘ │
     └───────────────┘         └───────────────┘
```

The architecture exploits **bank-group parallelism** inherent to the DDR4 specification:
* **Independent Bank Groups:** DDR4 organizes memory banks into distinct bank groups that can operate concurrently.
* **In-Memory Parameter Updates:** By placing logic units near or within these bank groups, parameter updates (e.g., applying gradients to weights) are performed locally in parallel across multiple bank groups.
* **Protocol Adherence:** The host memory controller communicates using standard DDR4 command sequences, while internal bank-group resources perform high-bandwidth local vector/element-wise updates without polluting the external channel.

---

## 2. Hierarchical Behavior-Level Modeling Structure

Because PIM hardware features diverse design trade-offs—such as compute capability per bank versus memory bandwidth—architects require a simulation environment that can rapidly evaluate different PIM configurations prior to fabrication.

To support this design space exploration, the methodology incorporates a **hierarchical behavior-level modeling structure**.

### Key Characteristics of the Modeling Framework:
* **Behavior-Level Abstraction:** Models functionality and timing at a high level of abstraction, enabling fast simulation runs for long DNN training sequences.
* **Hierarchical Organization:** Reflects the physical hierarchy of the PIM chip (from system interfaces down to bank groups, individual memory banks, and localized execution units).
* **Flexible Architecture Configuration:** Allows researchers to adjust architectural parameters, such as the number of active bank groups, memory timing constraints, and internal execution unit properties.
* **Component Extensibility:** Designed so that new execution modules, memory organizations, or custom logic blocks can be plugged into the structural hierarchy without requiring a total rewrite of the simulation engine.

This modeling environment provides the precise operational telemetry needed to evaluate hardware modifications and evaluate software scheduling strategies.

---

## 3. Scheduling Optimization: Task-Parallel vs. Data-Parallel Execution

Having a protocol-compliant PIM hardware base and a flexible simulation model solves the structural challenges, but performance depends on how workloads are scheduled onto the PIM resources.

DNN training phases present different execution traits. The parameter update phase can be structured in multiple ways across PIM memory banks and groups:
* **Data-Parallel Execution:** Distributing large parameter arrays uniformly across bank groups, where each bank group processes a slice of the dataset using the same operation.
* **Task-Parallel Execution:** Assigning different stages or distinct operational tasks to specific bank groups or PIM execution units.

To maximize execution efficiency, the framework incorporates a dedicated **scheduling optimization technique**.

```
 Workload & Hardware Parameters
               │
               ▼
┌─────────────────────────────┐
│   Scheduling Optimizer      │
│ ┌─────────────────────────┐ │
│ │ Task vs. Data Parallel  │ │
│ │ Trade-off Analysis      │ │
│ └─────────────────────────┘ │
└──────────────┬──────────────┘
               │
               ▼
 Optimal Execution Configuration
```

### Optimization Mechanism:
1. **Trade-Off Analysis:** The scheduler models the structural latency, bank-group availability, data transfer overheads, and hardware capabilities for both task-parallel and data-parallel configurations.
2. **Resource Alignment:** It evaluates how well each execution mode aligns with the hardware's bank-group parallelism and DDR4 timing requirements.
3. **Optimal Configuration Selection:** Based on the analytical trade-offs, the technique determines the optimal execution configuration for the target PIM hardware, maximizing compute throughput and memory bandwidth utilization.

---

## 4. End-to-End Methodology Integration

The three components form a unified research and design methodology:

1. **Architecture Definition:** The DDR4-extended PIM hardware design defines the underlying physical capabilities, using bank-group parallelism to execute parameter updates while maintaining standard memory commands.
2. **Behavioral Simulation:** The hierarchical modeling structure represents this PIM architecture in a flexible, extensible software framework, enabling detailed behavioral exploration of components and configurations.
3. **Algorithmic Mapping:** The scheduling optimization technique sits atop the modeling/hardware definition, analyzing task-parallel versus data-parallel execution trade-offs to yield the optimal configuration for any given parameter update workload.

By unifying extensible behavioral simulation, protocol-compliant hardware exploitation of bank-group parallelism, and trade-off-driven task/data scheduling, this co-design approach provides a complete pipeline for accelerating deep neural network training on next-generation PIM architectures.