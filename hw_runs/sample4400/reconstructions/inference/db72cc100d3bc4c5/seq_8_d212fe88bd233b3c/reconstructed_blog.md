# Enhancing Predictability in Multicore Systems: A Symmetric Approach to Timing Analysis and Resource-Aware Scheduling

In the design of high-performance multicore platforms, the primary challenge is no longer just raw throughput, but predictability. As we scale the number of cores, the contention for shared resources—such as memory controllers, interconnects, and caches—introduces significant timing jitter. Traditional timing analysis often treats these resources as black-box delays or simple overheads, failing to capture the complex interplay between core execution and resource access.

To address this, we propose a unified methodology that integrates symmetric timing analysis, resource-aware scheduling, and compositional schedulability tests to ensure strict timing guarantees for real-time tasks.

## The Problem: The Contention Gap

Most timing analysis frameworks are asymmetric; they focus primarily on the core's perspective, viewing resource access as a suspension of execution. However, in a multicore environment, the shared resource is often the bottleneck. When multiple cores request access simultaneously, the resulting contention creates non-deterministic delays that make it nearly impossible to prove that a system will meet its deadlines.

To solve this, we need a system that not only analyzes these delays symmetrically but also actively mitigates them through scheduling and optimizes the resulting timing guarantees.

## The Proposed Methodology

Our approach treats timing predictability as a three-stage pipeline: **Symmetric Modeling $\rightarrow$ Resource-Aware Scheduling $\rightarrow$ Compositional Validation.**

### 1. Symmetric Timing Analysis Framework
The foundation of this methodology is a timing analysis framework that models task execution from two complementary perspectives. Instead of viewing a task as a single stream of instructions, we decompose its behavior into:

*   **The Core-Centric Perspective:** This models the task as it executes on a processor core. The task runs until it reaches a point where it requires a shared resource, at which point it suspends.
*   **The Shared-Resource-Centric Perspective:** This models the task as a series of requests performed on shared resources. The task "executes" on the resource (e.g., a memory bus) until the request is satisfied, at which point it suspends and returns to core computation.

By modeling the system symmetrically, we can precisely capture the hand-off between computation and communication. This allows the analyst to identify exactly where contention occurs and how it propagates through the system.

### 2. Dependency- and Resource-Aware Scheduling
Once the timing behavior is modeled, the system must mitigate the contention identified in the analysis. We implement a runtime scheduling mechanism that transforms high-level user annotations into concrete scheduling constraints.

Users provide annotations specifying the resource consumption of each task—specifically targeting memory and bandwidth requirements. The scheduler then uses these annotations to:
*   **Identify Dependencies:** Map which tasks are likely to contend for the same shared resources at the same time.
*   **Enforce Constraints:** Translate these consumption profiles into scheduling constraints that prevent conflicting tasks from executing simultaneously on different cores.

By moving from "blind" scheduling to resource-aware scheduling, the system proactively reduces the interference that typically degrades timing predictability on multicore architectures.

### 3. Task-Level Composition for Schedulability
Even with optimized scheduling, proving that a complex set of tasks is schedulable can be difficult. A single schedulability test may be too pessimistic, rejecting a task set that is actually feasible in practice.

To overcome this, we employ a task-level composition method. Instead of relying on a single test, we derive timing guarantees from multiple different schedulability tests, all operating under the same scheduling algorithm. We then combine these results to cover additional schedulable task sets that would have been missed by any single test alone. 

This compositional approach allows the system to maintain the same scheduling algorithm while expanding the range of task sets that can be formally guaranteed to meet their deadlines.

## Why This Works: The Integrated Loop

The strength of this methodology lies in how these three components reinforce one another:

1.  **Analysis informs Scheduling:** The symmetric timing framework provides the granularity needed to create accurate user annotations. Because we understand the resource-centric perspective, we can precisely define the bandwidth and memory constraints the scheduler needs to enforce.
2.  **Scheduling enables Analysis:** By mitigating resource contention through the resource-aware scheduler, the timing behavior of the system becomes more deterministic. This reduces the variance in the symmetric analysis, making timing bounds tighter and more reliable.
3.  **Composition ensures Feasibility:** The composition method acts as the final validation layer. It ensures that the constraints imposed by the scheduler do not inadvertently make the system unschedulable, providing a mathematical safety net that maximizes the utility of the multicore platform.

By bridging the gap between how tasks are analyzed and how they are scheduled, this methodology transforms shared resource contention from a source of unpredictability into a manageable design constraint.