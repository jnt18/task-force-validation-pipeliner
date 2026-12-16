# One task pool for downloads and validation

Status: proposal, not implemented. It follows from
[steps_and_files.md](steps_and_files.md), which made steps and file types
take explicit inputs and gave both stages the same layers (see
`docs/source/api/internals.md`, "How tfvp runs a stage").

## The problem

The work of one entry has the same shape in both stages: small units,
some waiting for others, in an order known up front.

- **Downloads.** Files come in groups: an `.mtz` is made from the
  `-sf.cif`, so it waits for it.
- **Validation.** A step waits for the steps whose results it takes
  (`clashscore` reads the model `reduce` wrote). Steps that take `db`
  (comparisons) wait for the other steps of their entry, and
  `finish(db)` waits for every entry.

What runs in parallel today is the opposite in the two stages, and in
both it is limited:

| | Within one entry | Across entries |
|---|---|---|
| Downloads (`download_entry`) | the entry's groups at the same time | one entry after another, at most `prefetch` ahead |
| Validation (`validate_entry`, `Workers`) | one step after another | `workers` entries at the same time |

So a download of a few files leaves most of the 20 connections idle. With
`workers=4`, a slow step on one entry (MolProbity on a large model) keeps
that worker busy while its other steps wait, even if they do not depend on
it. And `update` holds an entry's validation until the whole entry is
downloaded and the entries before it are started.

## The idea

Treat every unit of work as a **task** in one dependency graph built up
front, and run any task whose dependencies are done on a free worker,
whichever entry it belongs to. Downloads and steps become the same kind of
thing; the scheduler does not need to know which entry a task is for,
only what it waits for and where it may run.

**Decided: `update` joins the stages.** Downloads and steps are tasks in
one graph, so an entry's steps start as soon as the files they read are
in, not when the entry (and the entries before it) is fully downloaded.
`download()` and `validate()` run the same scheduler on a graph with only
download tasks or only step tasks.

### Tasks

| Task | Runs | Done when |
|---|---|---|
| `Download(entry, group)` | as a coroutine on the event loop, limited by `connections` | its files are in the folder, or are `unavailable` or an `error` |
| `Step(entry, step)` | in the process pool (or in the main process, see below), limited by `workers` | `validate_step` returned a status |
| `FinishEntry(entry)` | main thread | summary written, records stored, README written, transient files deleted |
| `FinishRun` | main thread | every step's `finish(db)` called |

### Dependencies

All of them follow from what exists already:

- `Step(e, s)` depends on `Download(e, g)` for every group `g` that holds
  a file of a kind `s` reads (`file_kinds(s)` and `plan_entry`).
- `Step(e, s)` depends on `Step(e, t)` for every `t` in
  `dependencies(s, steps)` (parameters named after steps, `after`).
- `Step(e, s)` with `db` depends on every other `Step(e, ·)`, as now.
- `FinishEntry(e)` depends on every task of `e`.
- `FinishRun` depends on every `FinishEntry`.

The graph for one entry is the same for every entry with the same method,
so it is built once per run from the step classes and the file types,
like `levels` is now, and then trimmed per entry.

### What is decided up front, and what when a task is ready

Before scheduling, from the database alone, as now:

- **which steps an entry needs** (`_needed_steps`);
- **which files are missing** (`_pending_files`);
- **what does not apply**: a step whose `applies_to` excludes the entry's
  method, a file type that plans nothing for it. Such tasks are never
  created.

When a task becomes ready, its runner decides the rest, as now: a step
whose input was `unavailable` is `no_input`, and a step whose input step
failed is `no_input: needs <step>`. These cannot be known up front,
because they depend on downloads and other steps.

### One loop drives both

The main process runs one asyncio event loop. Download tasks are
coroutines on it, as `download_entry`'s groups are now. Step tasks are
sent to the process pool with `loop.run_in_executor`, so the loop sees
both kinds as awaitables. A small scheduler keeps the graph's ready
queue, starts tasks while their kind has capacity (`connections` for
downloads, `workers` for steps), and records each outcome in the main
thread as it arrives. The database is still touched only by the main
thread.

### Which ready task first

Run ready tasks in entry order (oldest entry first), so entries finish,
get recorded and free their disk space early instead of all finishing at
the end. With `keep_files=False` this keeps the downloaded files small.
A window of at most `n` entries in flight (as `prefetch` does now) stops
downloads from running far ahead of validation.

## What has to be solved

1. **Steps sharing a folder.** `reduce`, `clashscore`, `cablam`,
   `molprobity`, `charts` and the Phenix geometry steps all write to
   `validation/molprobity/`. When a step fails, `validate_step` removes the
   files that are new in its folder since it started, which in parallel
   would include another step's output. Options:
   - **a lock per (entry, folder)**: steps of one entry sharing a folder
     never run at the same time. Simple, and no step changes; it limits
     parallelism only among those steps.
   - each step tracks the files it wrote and removes only those. Needs
     every step (and every licensed command) to report its files.
   - a folder per step. Changes the layout users and READMEs know.

   Proposal: the lock, as a general **resource** a task can name (see 3).
2. **The `cache`.** `cablam` and `molprobity` put cctbx results in the
   entry's `cache`, and `charts` reuses them instead of computing them
   again. A cache lives in one process, so it is lost if an entry's steps
   run in different processes. Options: prefer the worker that ran the
   entry's earlier steps (affinity), or accept recomputing in `charts`.
   Proposal: affinity where it costs nothing (a free worker that holds the
   entry's cache is chosen first), recomputing otherwise; `cache` already
   has to be optional for a step.
3. **Tasks pinned to a place or limited by a resource.** Steps taking `db`
   run in the main process. Docker steps share one container per image,
   used one entry at a time today. Both fit as resources: `main` (the
   main process) and `container:<image>` (capacity 1, or more if a
   container takes concurrent `docker exec`). A task waits for its
   resources as for its dependencies.
4. **Recording per entry.** The summary, the `validation` and `metric`
   records and the README are written once per entry now. With tasks they
   can be recorded per step as each finishes, which also makes an
   interrupted run lose less; the summary and README stay per entry, in
   `FinishEntry`.
5. **Errors in the scheduler itself.** A task's runner never raises, but
   the pool can (a worker process killed). The scheduler records the
   tasks that were running as `error: worker process died` and goes on.

## What changes in the code

- `tfvp/validate/runner.py`: `levels` becomes a function returning the
  graph's edges for a set of steps (`dependencies` exists); `validate_entry`
  stays for running one entry without a pool (`step.run`'s counterpart for
  a whole entry, used in docs and tests).
- `tfvp/download/runner.py`: `plan_entry` is already per group; a
  `Download` task is one `download_group` call.
- A new `tfvp/tasks.py` (or `tfvp/scheduler.py`): `Task`, the graph, the
  ready queue, resources, and the loop that runs downloads and steps.
  Small and independent of the database, so it can be tested with fake
  tasks.
- `tfvp/validate/workers.py`: the pool runs one step per call instead of
  all steps of an entry.
- `tfvp/database/run.py`: `_download_and_validate` builds the tasks from
  `_needed_steps` and `_pending_files`, hands them to the scheduler, and
  records outcomes as they come. `prefetch` becomes the window of entries
  in flight.

`download_entry` and `validate_entry` keep working on their own, so the
principle "what you write works without the database" is untouched.

## Steps, in small commits

1. Measure first: time `update` with `workers=1, 2, 4` on a fixed set of
   about 20 entries (X-ray and cryo-EM, small and large), recording how
   long each step and download takes. This was already planned for
   choosing a default for `workers`, and it shows how much the pool
   would gain.
2. The scheduler module with fake tasks and its tests: dependencies,
   capacities, resources, entry order, a window, a task whose dependency
   failed.
3. The graph for one run from step classes and file types, with tests
   against today's `levels` order.
4. Validation through the scheduler, downloads unchanged: steps of all
   entries in the pool, the folder lock, affinity for the cache.
5. Downloads through the scheduler: `Download` tasks, steps depending on
   them.
6. Per-step recording and `FinishEntry`; `prefetch` becomes the window.
7. Measure again, and choose the defaults.

## Open questions

1. Is the gain worth it? Step 1 decides: if most time is in one long step
   per entry, parallel steps within an entry help little, and pooling
   across entries is what `workers` already does.
2. Should Docker steps get more than one `docker exec` at a time per
   container?
3. Should steps that share `validation/molprobity/` get folders of their
   own eventually, removing the lock?
4. Record per step (finer resume, more writes) or per entry (as now)?
