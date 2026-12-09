# Import help center files in parallel

Import FAQ rows from a spreadsheet, articles from a CMS export, and plain-text guides into one collection. Each document has a title, body, and source you can use to find the original entry.

> **Why a Task (not a Flow)?** This example fans out independent file-import jobs in parallel with `ctx.run` and `asyncio.gather`. Use Tasks for parallel fan-out batches, or combine them with a Flow via `ctx.invoke` (see [data-pipeline](../data-pipeline/)).

## Run the three-file quickstart

Install Python 3.11+ and the [Render CLI](https://render.com/docs/cli). From this directory, start the local task server:

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
render workflows dev -- python main.py
```

In a second terminal in the same directory, submit the included filenames:

```bash
render workflows start import_help_center --local --input-file quickstart.json
```

Copy the run ID and inspect the completed result:

```bash
render workflows tasks runs show <run-id> --local -o json
```

The first entry in `results` contains 15 documents from three files. For example, the first FAQ has the title `Where is my password reset email?` and source `faqs.csv#row=2`. The CMS article on reset links and the troubleshooting guide have the same fields.

## Run the larger import

```bash
render workflows start import_help_center --local --input-file large-batch.json
render workflows tasks runs list import_help_file --local -o json
```

The larger manifest imports 38 documents from 24 files. Look for child runs with the new batch's `parentTaskRunId` and compare the start and completion times of their attempts. Each file can start while other files are still running.

## Add your own files

Place UTF-8 files in [help_content/](./help_content/) and pass their filenames as a JSON array, as in [quickstart.json](./quickstart.json). Use the CSV header `question,answer`, a JSON array of objects with `title` and `content`, or a text guide with its title on the first line and body below. An invalid file contributes one entry to `errors`. The other files can still contribute documents. Repeating the import returns a fresh collection.

See the [import tasks](./help_center.py) for the format readers and the parallel batch. The older `process_file_batch` task still accepts the analysis fixtures in [sample_files/](./sample_files/).

## Deploy to Render

Create a [workflow service](https://render.com/docs/workflows-tutorial) from the repository. Set **Root Directory** to `file-processing`, **Build Command** to `pip install -r requirements.txt`, and **Start Command** to `python main.py`. After deployment, run the quickstart from this directory with the workflow slug:

```bash
render workflows start <workflow-slug>/import_help_center --input-file quickstart.json
```
