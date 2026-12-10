"""Import FAQ rows, CMS articles, and text guides into one document collection."""

import asyncio
import csv
import json
from io import StringIO
from pathlib import Path

from render import TaskContext, Workflows

app = Workflows()
CONTENT = Path(__file__).parent / "help_content"


def document(title, body, source: str) -> dict:
    if not all(isinstance(value, str) and value.strip() for value in (title, body)):
        raise ValueError(f"{source} needs a nonempty title and body")
    return {"title": title.strip(), "body": body.strip(), "source": source}


def parse_documents(name: str, text: str) -> list[dict]:
    suffix = Path(name).suffix.lower()
    if suffix == ".csv":
        rows = csv.reader(StringIO(text, newline=""), strict=True)
        if next(rows, []) != ["question", "answer"]:
            raise ValueError("Expected the CSV header question,answer")
        documents = []
        for number, row in enumerate((row for row in rows if row), start=2):
            if len(row) != 2:
                raise ValueError(f"Expected two CSV fields in record {number}")
            documents.append(document(row[0], row[1], f"{name}#row={number}"))
        return documents
    if suffix == ".json":
        articles = json.loads(text)
        if not isinstance(articles, list):
            raise ValueError("Expected a JSON array of articles")
        documents = []
        for index, article in enumerate(articles):
            if not isinstance(article, dict):
                raise ValueError(f"Expected an article object at index {index}")
            documents.append(document(article.get("title"), article.get("content"), f"{name}#/{index}"))
        return documents
    if suffix == ".txt":
        title, _, body = text.partition("\n")
        return [document(title, body, name)]
    raise ValueError("Expected a .csv, .json, or .txt file")


@app.task
def import_help_file(ctx: TaskContext, name: str) -> dict:
    try:
        if not isinstance(name, str) or Path(name).name != name or name in ("", ".", ".."):
            raise ValueError("Expected a filename in help_content")
        text = (CONTENT / name).read_text(encoding="utf-8-sig")
        return {"documents": parse_documents(name, text)}
    except FileNotFoundError:
        return {"file": name, "error": "File not found"}
    except (ValueError, csv.Error, IsADirectoryError) as error:
        return {"file": name, "error": str(error)}


@app.task
async def import_help_center(ctx: TaskContext, *names: str) -> dict:
    files = await asyncio.gather(*(ctx.run(import_help_file, name) for name in names))
    documents = [doc for file in files for doc in file.get("documents", [])]
    errors = [file for file in files if "error" in file]
    return {
        "files_submitted": len(names),
        "files_imported": len(names) - len(errors),
        "documents_imported": len(documents),
        "documents": documents,
        "errors": errors,
    }


if __name__ == "__main__":
    app.start()
