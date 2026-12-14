# Templates: where generated projects come from

The agent does not carry project templates and the model never writes project files. Every (language, kind) pair maps to a Cookiecutter template in a separate repository that has its own verification pipeline. The agent fetches the template at a pinned ref, bakes it once as a dry run to show the user the exact file list, and bakes it again after the user accepts.

## Registry

| Language | Kind | Repository | Directory | Ref |
|---|---|---|---|---|
| python | service | `TEMPLATE_PYTHON_REPO` (default `https://github.com/Sush-Shek/cookiecutter-python`) | `service` | `TEMPLATE_PYTHON_REF` (default `v0.1.0`) |
| python | cli | same | `cli` | same |
| python | worker | same | `worker` | same |
| python | library | same | `library` | same |
| java, node, typescript | all | not yet; the agent declines with a clear message | | |

The registry lives in `src/onboarding_agent/templates_registry.py` (`TemplateRegistry`). The CI job `templates` in this repository checks out the template repository at the same ref and bakes every kind, so a template change that breaks generation is caught here as well as in the template repository's own pipeline.

## How a bake works

1. `TemplateFetcher.resolve` turns the source into a local directory. A local path is used as is. A GitHub URL is downloaded once per ref as a source archive through the GitHub API (no `git` in the runtime image), extracted with path-traversal checks into `TEMPLATE_CACHE_DIR`, and reused afterwards.
2. `CookiecutterGenerator.catalogue(spec)` bakes into a scratch directory with `no_input=True` and the context below, lists the files, and attaches a category and a one-sentence purpose to each (`standards.py`). This list is the plan the user reviews. Claude, when configured, only rewrites the summary, the purposes and the risks; it cannot add or remove files.
3. `CookiecutterGenerator.generate(session, plan)` bakes again into `WORKSPACE_ROOT/<session>/<project>`, archives it and records a SHA-256. The template's post-generation hook writes `.template-provenance.json` into the project with the template name, version and inputs.

Context passed to every template:

| Key | Value |
|---|---|
| `project_name`, `project_slug` | the kebab-case project name resolved from the intent |
| `package_name` | the slug with underscores |
| `description` | the user's description, one line, at most 300 characters |
| `owner` | the owning team |
| `data_class` | `public`, `internal`, `confidential` or `restricted` |
| `python_version` | `3.12` by default |

Cookiecutter's own caches (`cookiecutters_dir`, `replay_dir`) are redirected into the workspace, so the runtime container keeps a read-only root filesystem.

## Pinning and upgrades

Production sets `TEMPLATE_PYTHON_REF` to a release tag of the template repository, for example `v0.1.0`, and the `TEMPLATE_REF` environment variable in `.github/workflows/ci.yml` to the same value. Upgrading the templates is a one-line change here plus a green `templates` job. Dependabot does not track this pin; review the template repository's CHANGELOG when bumping.

## Adding a language

1. Create `cookiecutter-<language>` with one directory per kind and the same verification pipeline (bake every kind, run the generated project's full gates on push, pull request and weekly).
2. Add the language to `Language` and to `SUPPORTED_LANGUAGES` in `models.py`, add intent hints in `agent/intent.py`, and add `template_<language>_repo` and `_ref` settings in `config.py`.
3. Extend `TemplateRegistry.__init__` with the new `(language, kind)` sources.
4. Add the language's tooling, standards and pipeline stages to `standards.py` (`TOOLS`, `STANDARDS`, `PIPELINE_STAGES` become per-language maps when the second language arrives) and purposes for its files.
5. Add a `templates` CI matrix entry for the new repository.

Nothing in the harness, the API, the UI, the audit ledger or the publisher changes.
