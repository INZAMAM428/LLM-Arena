# LLM Arena

**Compare small language models on your own machine.** Run the same prompts through local models, compare accuracy and speed, then click a score to read every answer behind it.

[INZAMAM428](https://github.com/INZAMAM428) · Python 3.11–3.12 · FastAPI · llama.cpp · Ollama

![LLM Arena showing the three-model CPU reference run and per-task results](docs/dashboard.png)

## Try the dashboard

On Windows, install Python 3.12 with `python` on PATH, extract the repository and double-click **Start-Windows.cmd**. Open [127.0.0.1:8004](http://127.0.0.1:8004). Press Ctrl+C in the console to stop.

On Linux or macOS, run these commands in the project directory.

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
python app.py
```

The dashboard opens with a recorded CPU benchmark on a fresh install. You can inspect all 90 answers without downloading weights or entering an API key. Click **Grounding** in the Qwen row and look for `gro-02`. The record says only that Ema owns a red bicycle. All three models gave a purchase year. The expected answer was `UNKNOWN`.

## Run your own comparison

Choose a runtime below, then click **New run**. Pick up to six installed models, select task groups, set a seed and choose one to five repetitions. Progress updates after each answer. **Stop run** lets the current request finish. Completed and partial runs stay in `runs/` and can be reopened from the history menu. CSV exports all attempts, including filtered-out rows. JSON includes the prompts, settings, model metadata and full responses.

### Ollama

Start [Ollama](https://ollama.com/download) locally and download a model, for example with `ollama pull qwen2.5:0.5b`. Check `ollama list`. The dashboard looks for local tags on port 11434 each time you open **New run**. If the service is offline, start it before reopening the dialog. Use local weights and disable cloud inference in your runtime for offline evaluation.

### llama.cpp and GGUF

Install [llama-server](https://github.com/ggml-org/llama.cpp/releases) and put it on PATH or set `ARENA_SERVER` to its full executable path before starting the app. Place trusted chat-ready GGUF files in `models/` or set `ARENA_MODELS` to a model directory. The CPU adapter uses four inference threads by default. Set `ARENA_THREADS` from 1 to 16 to change that.

To reproduce the reference setup, use [build b13813](https://github.com/ggml-org/llama.cpp/releases/tag/b13813) and run the following commands from an activated virtual environment. On Windows you can substitute `.venv\Scripts\python.exe` for `python`. The optional fetch downloads approximately 827 MiB from pinned Hugging Face revisions and verifies SHA-256 hashes against [the manifest](examples/models.json).

```bash
python fetch_models.py
python arena.py
python arena.py --models gguf:SmolLM2-135M-Instruct-Q4_K_M.gguf gguf:SmolLM2-360M-Instruct-Q4_K_M.gguf gguf:qwen2.5-0.5b-instruct-q4_k_m.gguf
```

The bare CLI lists detected model keys. Use `python arena.py --models all --repeats 3` to test every detected model, up to six. Run the CLI from the project root so the dashboard sees its default report. Use `--out report.json` for a separate file. Avoid concurrent CLI and dashboard benchmarks.

## Measured results

One Linux x86-64 CPU run, four llama.cpp inference threads, Q4_K_M instruct weights, seed 42 and one pass over 30 questions per model. [View all raw results](examples/cpu-run.json).

| Model | Correct | Accuracy | Median | p95 | Decode tokens/s | Peak RSS | Errors |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Qwen2.5 0.5B | 9/30 | 30.0% | 402 ms | 803 ms | 34.7 | 603 MiB | 0 |
| SmolLM2 135M | 2/30 | 6.7% | 522 ms | 1,095 ms | 79.4 | 238 MiB | 0 |
| SmolLM2 360M | 2/30 | 6.7% | 500 ms | 2,609 ms | 29.5 | 432 MiB | 0 |

The fastest decoder had a higher median response time than Qwen. Tokens per second measures generation speed, while end-to-end latency also depends on prompt processing and answer length. In this run, all three models scored zero on the arithmetic and Python groups. Inspect the responses to distinguish calculation errors from formatting failures.

## How scoring works

1. [The suite](suite.py) has six questions each on arithmetic, reasoning, Python output prediction, record grounding and structured JSON. The run records a hash of the full suite and system instruction. Each model sees the same shuffled order for each repetition. The seed increases by one per pass.
2. Models run sequentially with a 2,048-token context, temperature zero and a 48-token generation cap. Setup and one warmup request are recorded separately. GGUF setup includes hashing and starting a new server. Ollama may load weights during warmup or reuse a resident model.
3. Text grading ignores case, surrounding whitespace and one trailing period. Numeric answers require a single matching decimal value. JSON compares canonical representations, preserving array order and rejecting extra text, duplicate keys and type changes. Python questions ask for output predictions. The app never executes generated code.
4. Accuracy divides correct answers by attempted questions. Request errors count as misses. Startup failures leave unattempted rows empty and mark the run incomplete. Median and nearest-rank p95 use wall time for successful requests, even when the answer is wrong. Throughput divides total generated tokens by reported decode seconds for rows with both measurements.
5. llama.cpp memory is peak process RSS sampled every 100 ms. Ollama memory is the runtime-reported loaded size, with VRAM recorded separately when available. These measurements have different meanings. A dash indicates unavailable data.

## Verification

```bash
python -m unittest -v
python -m pip install playwright
python -m playwright install chromium
python browser_test.py
```

The unit suite regrades every reference response and checks derived metrics, digests, request validation, failures, cancellation, repeat order and both adapters using simulated HTTP responses. The browser test checks sorting, filtering, exports and mobile layout. Set `ARENA_TEST_MODEL` to an installed model key to also run live inference, history restoration and cancellation. Stop the dashboard before the browser test so port 8004 is free.

## Limits and provenance

These 30 public tasks measure short-answer correctness and instruction following together. A correct answer inside an explanation can fail. The sample is small, and strict formatting, token limits, chat templates, caching, quantization and machine load can change rankings. Compare complete runs with matching settings. The reference results cover llama.cpp on Linux. The Ollama adapter has simulated API coverage.

This is a single-user loopback app. Keep the server local. Review exported reports before sharing. Model weights are downloaded separately and retain their original terms. The manifest points to the [Qwen2.5 0.5B](https://huggingface.co/Qwen/Qwen2.5-0.5B-Instruct-GGUF), [SmolLM2 135M](https://huggingface.co/bartowski/SmolLM2-135M-Instruct-GGUF) and [SmolLM2 360M](https://huggingface.co/bartowski/SmolLM2-360M-Instruct-GGUF) files used in the reference run.
