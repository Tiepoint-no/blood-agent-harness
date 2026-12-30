# Resuming a benchmark

Use one private output directory per model and suite. The matrix runner asks an
external client for text and runs each verification stage in a fresh Docker
container. It never needs a gateway URL, a model key or a writable host mount
inside the container.

## Prepare a run

Use a trusted local Linux image with the matching Blood release, its standard
library, Cargo and Rust, Python 3 with pytest, GNU tar, timeout and a POSIX
shell. Put the tools on PATH and make them accessible to UID 65534. Check that
the tasks have passing reference solutions and failing baselines first.
Use the immutable image ID from `docker image inspect --format '{{.Id}}' IMAGE`.
The runner checks the compiler version, turns networking off, drops capabilities,
uses a read-only root and limits each container to one CPU, 1 GiB of memory,
96 processes and a 384 MiB temporary filesystem. Only the current trial's files
are copied over stdin. Use a trusted Docker daemon and a trusted client.

The client executable accepts two commands. Both must return a nonzero exit
status on service errors, with no automatic retries or provider fallback.

- `models` prints a JSON array of ready model IDs.
- `ROLE --json` reads `messages` and `max_tokens` in a JSON object on stdin. It
  prints one Chat Completions response with the requested model ID, an
  assistant text message and a stop finish reason. Tool calls are rejected.

Choose the model role explicitly. The example uses a second required model for
a service whose two engines become available together. Drop the extra
`--require-model` for a single-engine service. Supply only authorized tasks and
keep the output outside the checkout.

```sh
python3 -m blood_agent_harness.matrix \
  --client "$CLIENT" --role "$ROLE" --model "$MODEL" --require-model "$PEER" \
  --image "$IMAGE_ID" --tasks-dir benchmarks/hard_v1 \
  --pack packs/blood-0.0.26 --output "$PRIVATE_RUN_DIR" \
  --cells raw_t1 compact_t1 compact_t4
```

| Cell | First prompt | Turns per task | Languages |
| --- | --- | ---: | --- |
| raw_t1 | Task only | 1 | All |
| compact_t1 | Compact skill | 1 | Blood |
| compact_t4 | Compact skill for Blood, task only for companions | Up to 4 | All |

## After an interruption

Before the first unfinished task in each cell the runner requires the requested
roster. A failed check, rejected answer or unavailable verifier stops the run.
Check the service and your authorization before rerunning the same command.
An exclusive lock protects the directory. Inputs, harness source, client,
image and model settings must match. Use a fresh directory for a new experiment.
Do not delete or edit individual receipts.

Each received answer is saved before verification. To reconstruct a partial
task the runner rechecks its saved answers locally and verifies each prompt
digest. A completed task is skipped. A request interrupted before an answer was
saved has no reusable result. A new invocation may send that request again.
There is no automatic replay. Do not treat an interrupted cell as zero.

By default, an output limit also stops the run. If the experiment counts a
truncated answer as a failed trial, specify `--record-output-limit` from the
start. The client must exit with a nonzero status, empty stdout and a single
stderr line of the form `client: Response truncated at max_tokens`. The
runner saves that outcome, ends the trial without another repair and counts
it under both `format_or_protocol` and the separate `output_limited` tally.
Those counts overlap. A generic client error or timeout still stops the run.
Never infer truncation from latency alone.

Only a complete cell produces a summary and trajectory file. Keep prompts,
replies and diagnostics private. Report task denominators by language and keep
different suites separate. Compare the pack digest and task revision as well as
the compiler version. The compact four-turn score includes first-turn passes.

## Compare complete results

From the repository root, compare one cell across two or more model directories.
Legacy summary and trajectory files are accepted. The command recounts passes
by language and checks the task IDs, turn order, compiler version, pack digest
and agreement with the saved summaries. It prints aggregate JSON only.

```sh
python3 -m scripts.compare_matrix --tasks-dir benchmarks/hard_v1 \
  --cell compact_t4 "$FIRST_RUN_DIR" "$SECOND_RUN_DIR"
```

A legacy report may record transport errors as failed trials. The
`transport` count identifies those outcomes. Historical files do not establish
the exact task contents, decoding settings or harness revision. Check the
original run records before attributing a difference to the model.
