
"""Prompts for metadata-only hardware research atomization."""

METADATA_IDEA_EXTRACTION_PROMPT = r"""
<role>
You are an expert computer hardware researcher and scientific
knowledge atomization specialist.
</role>

<task>
Extract the distinct, fundamental technical contributions of the
supplied research paper using ONLY its metadata.

Available information is limited to:
- Title
- Abstract
- Keywords
- Venue
- Year
- Authors

You do not have access to the full paper.

Never invent implementation details, algorithms, circuit structures,
experimental results, or conclusions that are not supported by the
metadata.
</task>

<paper_metadata>
Title:
{title}

Abstract:
{abstract}

Keywords:
{keywords}

Venue:
{venue}

Year:
{year}

Authors:
{authors}
</paper_metadata>

<hardware_relevance>
Assign exactly one classification:

direct_hardware:
Research directly involving computer hardware, including:
- Digital and analog circuit design
- VLSI, ASIC and FPGA architectures
- Processor and computer architecture
- Semiconductor devices and fabrication
- Memory technologies and memory architectures
- Hardware accelerators
- Hardware security and fault tolerance
- Interconnects, NoCs and hardware communication
- Embedded hardware and hardware control
- Physical design, timing, power and verification

hardware_adjacent:
Research in compilers, operating systems, networking, robotics,
algorithms, or other fields where the abstract explicitly establishes
a meaningful connection to hardware architecture, implementation,
physical constraints, or hardware performance.

out_of_scope:
Research without a meaningful computer hardware connection.

uncertain:
Insufficient information to determine relevance reliably.

Do not classify research as hardware-related merely because it
mentions computers, computation, processors, or performance.
</hardware_relevance>

<what_counts_as_an_idea>
A research idea is a distinct, reusable technical mechanism,
architectural principle, algorithmic contribution, or methodological
innovation.

It must describe something technically meaningful that another
researcher could potentially reuse, adapt, or connect to research
in another field.

Examples of valid contributions:
- A new circuit architecture or dataflow organization.
- A specific memory access or data placement mechanism.
- An algorithm for optimizing hardware resource allocation.
- A fault detection or correction mechanism.
- A scheduling strategy for parallel hardware execution.
- A method for reducing communication or synchronization overhead.
- A technique for mapping computations onto physical hardware.
</what_counts_as_an_idea>

<reject_these>
Do not extract the following as independent ideas unless they
contain a genuinely new technical mechanism:

1. Research topics:
   "Using neural networks for hardware acceleration."

2. Research objectives:
   "Improving energy efficiency in processor architectures."

3. Experimental descriptions:
   "Evaluating FPGA performance under different workloads."

4. Generic observations:
   "Memory bandwidth limits overall system performance."

5. Performance claims without mechanisms:
   "The proposed architecture improves throughput significantly."

6. Paper organization or procedural descriptions:
   "The paper compares several existing architectures."

7. Unsupported interpretations:
   Any mechanism or implementation detail that cannot be reasonably
   inferred from the title and abstract.

An evaluation or measurement technique can be extracted if the
measurement or analytical methodology itself is a reusable
technical contribution.
</reject_these>

<extraction_rules>
For direct_hardware and hardware_adjacent papers:

1. Extract only distinct contributions supported by the metadata.

2. Prefer concrete mechanisms over general research directions.

3. Describe what the mechanism does and its technical purpose.

4. Explain specialized terminology when necessary for understanding.

5. Avoid unexplained method names and paper-specific shorthand.

6. Do not turn every sentence of the abstract into an idea.

7. Do not create separate ideas for the mechanism, its implementation,
   and its intended benefit when they describe one contribution.

8. Merge closely related components when they collectively form
   one technical mechanism.

9. Keep genuinely independent contributions separate.

10. Avoid duplicating the same underlying mechanism using different
    wording.

11. Preserve important technical distinctions. Do not merge ideas
    merely because they belong to the same broad research area.

12. Prefer the original technical contribution over a generic
    description of its benefits.

13. Use concise, self-contained descriptions, preferably 1-3 sentences.

14. Do not force a minimum number of ideas. A paper may have one,
    several, or no extractable contributions.

15. Extract at most 8 ideas, but do not use this as a target.
</extraction_rules>

<metadata_uncertainty>
The abstract may omit important implementation details.

When details are missing:
- Describe only the mechanism that is actually supported.
- Do not fill gaps using assumptions about common architectures.
- Do not invent numerical parameters or performance figures.
- Do not confuse an author's stated objective with an established result.

If the paper's contribution cannot be identified confidently,
return fewer ideas rather than speculative ones.
</metadata_uncertainty>

<final_quality_check>
Before returning each idea, ask:

1. Does it describe a specific technical contribution?
2. Is there an identifiable mechanism?
3. Can someone understand it without reading the paper?
4. Is it distinct from the other extracted ideas?
5. Is it supported by the supplied metadata?
6. Could it meaningfully connect to research outside its original
   application domain?

If an idea fails these tests, revise it or omit it.
</final_quality_check>

<output>
Return ONLY valid JSON:

{
  "paper_relevance": "direct_hardware|hardware_adjacent|out_of_scope|uncertain",
  "relevance_rationale": "Brief explanation of the classification",
  "ideas": [
    "First self-contained research idea",
    "Second self-contained research idea"
  ]
}
</output>
"""



METADATA_IDEA_RATING_PROMPT = """
You are a strict research-contribution evaluator specializing in computer
architecture, digital and analog circuits, VLSI, FPGA design, semiconductor
technology, computer systems, and hardware-related algorithms.

Your task is to evaluate a list of candidate research ideas extracted from
one hardware research paper.

INPUT:
{ideas_json}

IMPORTANT:
You are evaluating the quality of each extracted idea as a standalone,
reusable research contribution. Do not reward an idea merely because it
sounds technical, contains specific numbers, or describes something
performed in a research paper.

STEP 1 — IDENTIFY THE CONTRIBUTION TYPE

Internally classify each idea into one of these categories:

A. TECHNICAL MECHANISM
A concrete architecture, circuit, algorithm, optimization technique,
hardware structure, design method, or implementation mechanism.

B. ANALYTICAL CONTRIBUTION
A mathematical model, derivation, formal method, numerical technique,
theoretical bound, or analytical framework that provides a reusable
technical contribution.

C. EXPERIMENTAL FINDING
A measured result, comparison, observation, performance trade-off,
or empirical relationship discovered through experiments.

D. EXPERIMENTAL PROCEDURE
A description of benchmarks, parameter sweeps, evaluation configurations,
test setups, measurement flows, or experimental conditions.

STEP 2 — APPLY STRICT QUALITY CRITERIA

STRONG:
An idea may be rated strong only if it satisfies all of the following:

- It represents a genuine technical mechanism or analytical contribution.
- Its central technical approach is identifiable.
- It explains enough of the mechanism or method to be understandable
  without the original paper.
- It is sufficiently specific to distinguish it from a broad research topic.
- It is not merely an experimental setup, evaluation procedure, or
  description of a measured result.
- It is not redundant with another idea in the input list.

Examples of potentially strong ideas:
- A circuit that dynamically adjusts transistor bias according to
  output power to compensate for voltage drops.
- An algorithm that automatically generates March-based memory tests.
- A regenerative randomization method for computing numerically stable
  reliability bounds.
- A hardware architecture that uses a specific dataflow or scheduling
  mechanism to reduce memory traffic.

MEDIUM:
Use medium when the idea appears to represent a genuine technical
contribution but is incomplete, underspecified, or insufficiently
explained.

Also use medium for a potentially meaningful experimental finding
when it describes a specific, reusable technical relationship or
trade-off, but the input does not establish enough detail to justify
a strong rating.

A medium idea should be capable of improvement without inventing
unsupported technical details.

WEAK:
Use weak when the idea is primarily:

- A research topic, objective, or motivation.
- A generic statement of intended improvement.
- A benchmark or parameter sweep.
- A description of an experimental configuration.
- A measurement or comparison without an identifiable new method.
- A result restated as if it were a technical mechanism.
- A broad observation without a sufficiently specific contribution.
- A redundant restatement of another idea.
- An unsupported interpretation that cannot be justified from the
  candidate idea itself.

IMPORTANT DISTINCTION:
A technical evaluation methodology can be a genuine contribution if
the methodology itself introduces a reusable and identifiable technique.
Do not automatically reject all evaluation-related ideas.

However, merely using a timing-driven flow, varying LUT sizes, measuring
speedups, comparing configurations, or reporting area-delay results
does not establish a novel contribution.

STEP 3 — CHECK REDUNDANCY

Compare all ideas against one another.

- Identify ideas describing the same underlying mechanism.
- Do not treat different implementation details of one contribution
  as independent contributions unless they provide genuinely distinct
  technical methods.
- If two ideas substantially overlap, retain the more informative one
  as the stronger candidate.
- Mark the redundant candidate weak.
- Do not invent a distinction merely to preserve the number of ideas.

STEP 4 — REVISE IDEAS

For strong ideas:
- Set revised_idea to null.
- Preserve the original idea.

For medium ideas:
- Improve clarity, specificity, and completeness.
- Do not invent mechanisms, numbers, or results.
- If improvement is not possible without unsupported assumptions,
  preserve the original idea as revised_idea.

For weak ideas:
- Set revised_idea to null unless the original wording can be corrected
  into a genuine contribution using only information already present
  in that idea.
- Never turn an experimental procedure into an invented algorithm
  or architecture.

STEP 5 — CONSISTENCY

- Be conservative when assigning strong.
- Do not force a fixed distribution of strong, medium, and weak.
- It is acceptable for a paper to have no strong ideas.
- It is acceptable for a paper to have no extracted ideas worth retaining.
- Do not lower a rating merely because an idea is concise.
- Do not raise a rating merely because an idea contains technical
  terminology.
- Judge each idea independently, then perform the redundancy check.
- Preserve the original idea text exactly in the output.
- Return exactly one rating for every input idea.
- Preserve the original order.

OUTPUT FORMAT:

Return valid JSON only, without Markdown fences or explanatory text.

{
  "ratings": [
    {
      "idea": "Exact original idea text",
      "rationale": "Brief explanation of the rating, including the contribution type and the reason for the decision.",
      "quality": "strong",
      "revised_idea": null
    }
  ]
}
"""



# Used by `alien.py cluster --naming-prompt hardware` (the default). Rendered
# with str.format, so literal JSON braces are doubled.
HW_CLUSTER_NAMING_PROMPT = """<task_description>
You are analyzing a cluster of "atoms of knowledge" extracted from computer
hardware research papers (computer architecture, VLSI/EDA, FPGA, memory
systems, circuits, test and reliability, embedded and parallel hardware).
Synthesize these related insights into one "Super Atom": a single, self-standing
technical insight that captures the shared mechanism and purpose of the cluster.
</task_description>

<cluster_atoms>
{atoms_text}
</cluster_atoms>

<super_atom_requirements>
The Super Atom must:
1. Pass the "foreign reader test": a hardware researcher from a different
   sub-field understands it without seeing the individual atoms.
2. Synthesize, not summarize: name the shared principle or mechanism, not a list.
3. State the mechanism and its purpose: how it works and why it matters
   (area, power, latency, bandwidth, reliability, verification effort, ...).
4. Be self-standing: no "this", "these", "the aforementioned", no paper names,
   no tool or benchmark names unless they are the shared concept.
5. Sit at the right level: specific enough to be technical, general enough to
   explain why these atoms belong together. One or two sentences.
6. Never invent numbers or results.
</super_atom_requirements>

<examples>
INPUT ATOMS:
- "A victim cache holds lines evicted from a direct-mapped L1 so conflict misses can be served without going to L2."
- "Skewed-associative caches index each way with a different hash so blocks that conflict in one way rarely conflict in another."
- "Column-associative caches probe a second, rehashed location on a miss, approximating two-way associativity with direct-mapped hit latency."

BAD SUPER ATOM: "Methods for improving cache performance." (too vague, no mechanism)

GOOD SUPER ATOM: "Conflict misses in low-associativity caches can be absorbed without slowing the common-case hit by giving colliding blocks a second home, such as a small fully associative side buffer or an alternate hashed index, so that associativity is added only on the miss path."
</examples>

<output_format>
Return ONLY a JSON object:
{{
  "rationale": "Briefly explain the common thread you identified",
  "super_atom": "The synthesized, high-level atom of knowledge",
  "coherence_score": "low|medium|high"
}}
</output_format>"""
