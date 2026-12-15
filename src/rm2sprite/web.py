"""Flask web GUI for rm2sprite.

Run:
    uv run web
Then open http://127.0.0.1:5057 in a browser.
"""

from __future__ import annotations

import argparse
import io
import math
import threading
import webbrowser
from pathlib import Path

from flask import Flask, jsonify, render_template, request, send_file, send_from_directory
from PIL import Image

from .core import (
    DEFAULT_FOLDER,
    DEFAULT_HOST,
    DEFAULT_RENDER_SCALE,
    build_export,
    cache_path_for,
    list_documents,
    load_document_pages,
    load_manifest,
)

PACKAGE_DIR = Path(__file__).resolve().parent
ASSETS_DIR = PACKAGE_DIR / "web_assets"

app = Flask(
    __name__,
    template_folder=str(ASSETS_DIR),
    static_folder=str(ASSETS_DIR),
    static_url_path="/static",
)


@app.get("/")
def index():
    return render_template("index.html")


@app.get("/api/documents")
def api_documents():
    host = request.args.get("host", DEFAULT_HOST).strip() or DEFAULT_HOST
    path = request.args.get("path", DEFAULT_FOLDER)
    try:
        documents = list_documents(host, path)
    except RuntimeError as error:
        return jsonify({"error": str(error)}), 400
    return jsonify({"documents": documents})


@app.post("/api/load_document")
def api_load_document():
    data = request.get_json(silent=True) or {}
    host = (data.get("host") or DEFAULT_HOST).strip()
    document_id = str(data.get("id") or "")
    name = str(data.get("name") or document_id)
    force = bool(data.get("force", False))

    if not document_id:
        return jsonify({"error": "Document ID is required."}), 400

    try:
        scale = float(data.get("scale") or DEFAULT_RENDER_SCALE)
    except (TypeError, ValueError):
        return jsonify({"error": "Scale must be a number."}), 400
    if not math.isfinite(scale) or scale <= 0 or scale > 8:
        return jsonify({"error": "Scale must be between 0 and 8."}), 400

    try:
        manifest = load_document_pages(
            host=host,
            document_id=document_id,
            name=name,
            scale=scale,
            force=force,
        )
    except (RuntimeError, ValueError, OSError) as error:
        return jsonify({"error": str(error)}), 400

    return jsonify(manifest)


@app.get("/api/page_image/<document_id>/<int:page_index>.png")
def api_page_image(document_id: str, page_index: int):
    try:
        doc_dir = cache_path_for(document_id)
    except ValueError as error:
        return jsonify({"error": str(error)}), 400
    filename = f"page_{page_index}.png"
    if not (doc_dir / filename).exists():
        return jsonify({"error": "Page image not found."}), 404
    return send_from_directory(doc_dir, filename)


@app.post("/api/export")
def api_export():
    data = request.get_json(silent=True) or {}
    document_id = str(data.get("doc_id") or "")
    try:
        page_index = int(data.get("page_index") or 0)
        doc_dir = cache_path_for(document_id)
    except (TypeError, ValueError) as error:
        return jsonify({"error": str(error)}), 400

    manifest = load_manifest(doc_dir)
    if manifest is None:
        return jsonify({"error": "Load the document first."}), 400
    if not 1 <= page_index <= len(manifest["pages"]):
        return jsonify({"error": "Page not found."}), 400

    page_file = doc_dir / f"page_{page_index}.png"
    if not page_file.exists():
        return jsonify({"error": "Page image not found."}), 404

    config = data.get("config") or {}
    if not isinstance(config, dict):
        return jsonify({"error": "Layout config must be an object."}), 400
    export_format = str(data.get("format") or "sheet")
    try:
        with Image.open(page_file) as image:
            export_bytes, filename, mimetype, frame_count = build_export(
                image=image,
                config=config,
                base_name=manifest.get("name") or document_id,
                export_format=export_format,
            )
    except (ValueError, KeyError, TypeError, OSError) as error:
        return jsonify({"error": str(error)}), 400

    response = send_file(
        io.BytesIO(export_bytes),
        mimetype=mimetype,
        as_attachment=True,
        download_name=filename,
    )
    response.headers["X-Frame-Count"] = str(frame_count)
    return response


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Run the rm2sprite web GUI.")
    parser.add_argument("--host", default="127.0.0.1", help="GUI bind address.")
    parser.add_argument("--port", type=int, default=5057, help="GUI port.")
    parser.add_argument(
        "--no-browser",
        action="store_true",
        help="Do not open the browser automatically.",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> None:
    args = parse_args(argv)
    url = f"http://{args.host}:{args.port}"
    if not args.no_browser:
        threading.Timer(0.7, webbrowser.open, args=(url,)).start()
    print(f"rm2sprite web GUI: {url}")
    app.run(host=args.host, port=args.port, debug=False, threaded=True)


if __name__ == "__main__":
    main()
