# alien-space-hardware

Replication of *The Alien Space of Science* (arXiv 2603.01092) on computer-hardware papers.
See [README_HW.md](README_HW.md) for how to run the pipeline.

Atomization (the LLM step) runs daily on GitHub Actions with the free Gemini tier:
see [.github/workflows/atomize.yml](.github/workflows/atomize.yml). Results land in
`hw_runs/main/papers/`. Large raw corpus files (DBLP dump, OpenAlex) stay local and are not
in this repository.
