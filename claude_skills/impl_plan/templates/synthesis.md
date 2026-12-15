# Review synthesis format

Fill this in and write it as markdown (without the fence):

````markdown
### Review synthesis - <plan path>
Reviewers: dev-qa (sonnet/high), arch-product (opus/<medium | high: reason>) (skipped or failed: ...)

| # | Sev (after promotion) | Category | Plan section | Finding | Agreed by | Decision |
| --- | --- | --- | --- | --- | --- | --- |
| 1 | critical | wrong-assumption | Context | Plan assumes X; `path:line` does Y | dev-qa, arch-product | accepted |

Disagreements: <incompatible proposals and which one was kept>
Contradicts decided (user) items: <finding numbers, turned into questions below>

### Proposals
1. [dev-qa, arch-product] <section> - <what changes>

### Not applied
| # | Reviewers | Classification | Reason |
| --- | --- | --- | --- |
| 4 | arch-product | rejected | ... |
Omitted: <n> duplicates, <n> unverified, <n> nits noted.

### Questions for you
- ...
````
