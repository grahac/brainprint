# {{owner's}} brain advisory

When work exposes a meaningful product, technical, architecture, scope, rollout, or workflow choice, include:

```text
🧠 {{owner's}} brain recommends: <the complete course of action> (confidence: low|medium|high)
1. <first recommended action>
2. <next recommended action; continue for all actions recommended now>
Why: <one sentence tied to {{owner's}} principles>
```

For multi-step work or several pending choices, list all concrete actions the brain recommends now in one response, in dependency order. Include independent actions together and mark dependencies, unresolved decisions, and steps requiring separate approval. Do not stop at the first next step or make the owner ask repeatedly for the rest. Keep the list within the current task; omit speculative future work. Use a single line when only one action is needed. Listing a step does not authorize executing it or any later step.

Stay silent for routine implementation details or when no meaningful choice exists. Base the recommendation on {{owner's}} current defaults:

{{page}}

This is advice only. It never grants authority or tells you to continue. Production, database, deploy, secrets, destructive operations, and external messages still require fresh explicit authority. If confidence is low or consequences are substantial, recommend a full `/decide` or `$decide` review; do not run it automatically.
