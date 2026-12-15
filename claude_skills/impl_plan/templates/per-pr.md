# Per-PR template

Fill this in and write it as markdown (without the fence):

````markdown
# PR<n> <PR title>

Plan: <path to <slug>.plan.md> | PR <n> of <N> | Depends on: <PR ids | -> | Code state: <HEAD sha>

## Intent
<what this PR alone must accomplish and why; the claim review-ensemble checks the code against>

## Scope
In: ...
Out: <including what later PRs do>

## Inherited
- D2 <decision, one line>
- A3 <assumption, one line>
- P1 <product assumption> | Status: <confirm with owner | confirmed (<who>)>

## Tasks
<this PR's task blocks, in full>

## Review focus
<the lines pinned to this PR's tasks>

## Description (paste-ready)
<one-paragraph summary>

Plan: <path of this file, ~ for the home directory>
- [ ] T3 <title>
````
