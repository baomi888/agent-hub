import json

import pymupdf
import pytest
from fastapi import HTTPException

from service.reader_pages import render_page


def test_reading_regions_and_bounds(tmp_path):
    path = tmp_path / "reader.pdf"
    with pymupdf.open() as doc:
        page = doc.new_page()
        page.insert_text((40, 60), "Lesson one")
        page.insert_text((40, 100), "x = 3")
        page.draw_rect((40, 110, 100, 170))
        doc.new_page()
        doc.save(path)
    result = render_page(path, 1, "read", 600)
    assert "no-store" in result.headers["cache-control"]
    blocks = json.loads(result.body)["blocks"]
    assert blocks[0]["text"] == "Lesson one"
    assert "box" in blocks[1] and "box" in blocks[2]
    assert json.loads(render_page(path, 2, "read", 600).body)["scan"]
    assert json.loads(render_page(path, 1, "info", 600).body)["count"] == 2
    assert render_page(path, 1, "image", 600).body.startswith(bytes.fromhex("ffd8"))
    for index in [0, 3]:
        with pytest.raises(HTTPException) as exc:
            render_page(path, index, "read", 600)
        assert exc.value.status_code == 404


def test_invalid_file(tmp_path):
    path = tmp_path / "wrong.pdf"
    path.write_bytes(b"invalid")
    with pytest.raises(HTTPException) as exc:
        render_page(path, 1, "image", 600)
    assert exc.value.status_code == 422
