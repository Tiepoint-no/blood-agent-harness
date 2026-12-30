# Which Blood examples fit a compact coding prompt?

29 December 2026

## Language evidence

Blood lets a local declared with `let` change. Enum variants use a leading dot. A fallible function declares `fails`, returns an ordinary success value and can propagate an error with `?`. A string's byte positions matter when slicing UTF-8. These are places where transferring Rust syntax produces misleading code. See the upstream [0.0.25 skill](https://github.com/anomalyco/blood/blob/v0.0.25/skills/blood/SKILL.md) and [0.0.26 skill](https://github.com/anomalyco/blood/blob/v0.0.26/skills/blood/SKILL.md).

The compact cards demonstrate parsing, failure translation, propagation, vector construction and byte iteration in a standalone meter example. Both pinned compilers accepted the example. The pack manifests record the compiler hashes and snippet checks for [0.0.25](../../../packs/blood-0.0.25/manifest.json) and [0.0.26](../../../packs/blood-0.0.26/manifest.json). The harness tests also check that the generated cards match their sources and fit the tier limits.

## Peer-reviewed evidence

- Giagnorio et al., [Enhancing Code Generation for Low-Resource Languages: No Silver Bullet](https://doi.org/10.1109/ICPC66645.2025.00058), ICPC 2025. In-context examples helped across the models studied, with gains varying by model size.
- Lin et al., [Retrieval-Augmented Code Generation of Low-Resource Programming Languages](https://doi.org/10.1109/APSEC66846.2025.00106), APSEC 2025. Their PEARL system improved generation on five languages by incorporating external programming knowledge.

Neither study measured these Blood packs. The meter example tests whether a fixed, short reference can reduce syntax and API mistakes. Keep benchmark solutions and protected assertions out of the prompt. A compiler check establishes that an example is valid. Its effect on task success needs a separate paired measurement.
