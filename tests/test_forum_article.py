"""Rich forum documents: bounded validation and compatibility storage."""

import importlib.util
import json
import os
import sqlite3
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest.mock import patch


def paragraph(text="hello"):
    return {"type": "paragraph", "content": [{"type": "text", "text": text}]}


def article(*nodes):
    return {"version": 1, "doc": {"type": "doc", "content": list(nodes)}}


class ArticleValidationTests(unittest.TestCase):
    def setUp(self):
        self.assertIsNotNone(importlib.util.find_spec("core.forum_article"), "article validator is required")
        from core.forum_article import load_article, validate_article

        self.validate = validate_article
        self.load = load_article

    def test_extracts_text_captions_and_unique_image_hashes_in_document_order(self):
        image = {
            "type": "image",
            "attrs": {"hash": "0123456789abcdef", "width": 320, "height": 240, "caption": "示意图"},
        }
        doc = article(paragraph("@alice"), image, paragraph("after"), image)
        canonical, body, hashes = self.validate(doc)
        self.assertEqual(canonical, doc)
        self.assertEqual(body, "@alice\n示意图\nafter\n示意图")
        self.assertEqual(hashes, ["0123456789abcdef"])
        self.assertEqual(self.load(json.dumps(canonical)), canonical)

    def test_supports_lists_tables_code_and_safe_marks(self):
        doc = article(
            {
                "type": "heading",
                "attrs": {"level": 2},
                "content": [
                    {
                        "type": "text",
                        "text": "标题",
                        "marks": [
                            {"type": "bold"},
                            {
                                "type": "link",
                                "attrs": {
                                    "href": "https://example.com/a",
                                    "target": "_self",
                                    "rel": "nofollow",
                                    "class": "custom",
                                },
                            },
                        ],
                    }
                ],
            },
            {
                "type": "orderedList",
                "attrs": {"start": 2},
                "content": [{"type": "listItem", "content": [paragraph("第一项")]}],
            },
            {
                "type": "table",
                "content": [
                    {
                        "type": "tableRow",
                        "content": [
                            {
                                "type": "tableHeader",
                                "attrs": {"colspan": 1, "rowspan": 1, "colwidth": [120]},
                                "content": [paragraph("列")],
                            }
                        ],
                    }
                ],
            },
            {"type": "codeBlock", "attrs": {"language": "python"}, "content": [{"type": "text", "text": "print(1)"}]},
        )
        canonical, body, _ = self.validate(doc)
        link = canonical["doc"]["content"][0]["content"][0]["marks"][1]
        self.assertEqual(
            link["attrs"], {"href": "https://example.com/a", "target": "_blank", "rel": "noopener noreferrer nofollow"}
        )
        self.assertEqual(body, "标题\n第一项\n列\nprint(1)")

    def test_rejects_unsafe_links_attrs_unknown_nodes_and_bad_hierarchy(self):
        invalid = [
            {"version": True, "doc": {"type": "doc"}},
            article({"type": "text", "text": "outside paragraph"}),
            article({"type": "script"}),
            article({"type": "paragraph", "attrs": {"onclick": "bad"}}),
            article({"type": "image", "attrs": {"hash": "0123456789abcdef", "src": "https://evil"}}),
            article({"type": "image", "attrs": {"hash": "0123456789abcdef", "width": -1}}),
            article({"type": "listItem", "content": [paragraph()]}),
            article({"type": "bulletList", "content": [paragraph()]}),
            article({"type": "table", "content": [paragraph()]}),
            article({"type": "codeBlock", "content": [{"type": "text", "text": "a", "marks": [{"type": "bold"}]}]}),
        ]
        for href in [
            "javascript:alert(1)",
            "data:text/html,hi",
            "//evil.com",
            "/relative",
            "https://",
            "https://good.com\n.evil",
        ]:
            invalid.append(
                article(
                    {
                        "type": "paragraph",
                        "content": [
                            {"type": "text", "text": "link", "marks": [{"type": "link", "attrs": {"href": href}}]}
                        ],
                    }
                )
            )
        for value in invalid:
            with self.subTest(value=value), self.assertRaises(ValueError):
                self.validate(value)

    def test_limits_text_nodes_depth_images_and_serialized_size(self):
        image = {"type": "image", "attrs": {"hash": "0123456789abcdef"}}
        nested = paragraph()
        for _ in range(12):
            nested = {"type": "blockquote", "content": [nested]}
        invalid = [
            article(paragraph("x" * 20001)),
            article(*([image] * 10)),
            article(*([paragraph()] * 2501)),
            article(nested),
            article({"type": "codeBlock", "attrs": {"language": "x" * (512 * 1024)}}),
        ]
        for value in invalid:
            with self.subTest(kind=str(value)[:80]), self.assertRaises(ValueError):
                self.validate(value)
        self.assertEqual(len(self.validate(article(paragraph("x" * 20000)))[1]), 20000)

    def test_loading_legacy_or_damaged_data_is_safe(self):
        for raw in [None, "", "not json", "[]", "null", '{"version":2}', '{"version":1,"doc":{"type":"script"}}']:
            with self.subTest(raw=raw):
                self.assertIsNone(self.load(raw))

    def test_canonical_link_attributes_cannot_grow_past_the_storage_limit(self):
        link = {"type": "link", "attrs": {"href": "https://example.com/" + "a" * 345}}
        doc = article(
            *[{"type": "paragraph", "content": [{"type": "text", "text": "x", "marks": [link]}]} for _ in range(1000)]
        )
        self.assertLess(len(json.dumps(doc).encode()), 512 * 1024)
        with self.assertRaises(ValueError):
            self.validate(doc)

    def test_accepted_document_near_size_limit_round_trips_from_compact_storage(self):
        link = {"type": "link", "attrs": {"href": "https://example.com/" + "a" * 339}}
        doc = article(
            *[{"type": "paragraph", "content": [{"type": "text", "text": "x", "marks": [link]}]} for _ in range(1000)]
        )
        canonical = self.validate(doc)[0]
        self.assertEqual(self.load(json.dumps(canonical, separators=(",", ":"))), canonical)


class _ArticleTestEnvironment(unittest.TestCase):
    def setUp(self):
        from core import config, kb_board, session

        self.config, self.board, self.store = config, kb_board, session
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path = os.path.join(self.tmp.name, "forum.db")
        # The router opens thread-local pooled connections. Keep test ownership of
        # those handles so Windows can remove the temporary database afterwards.
        connect = sqlite3.connect
        self.connections = []

        def tracked_connect(*args, **kwargs):
            kwargs["check_same_thread"] = False
            conn = connect(*args, **kwargs)
            self.connections.append(conn)
            return conn

        connection_patch = patch.object(sqlite3, "connect", tracked_connect)
        connection_patch.start()
        self.addCleanup(connection_patch.stop)
        self.addCleanup(lambda: [conn.close() for conn in self.connections])
        self.patches = [
            patch.object(session, "_db_path", lambda: self.path),
            patch.object(kb_board, "COOLDOWN", 0),
            patch.object(config, "DATA_DIR", self.tmp.name),
        ]
        for p in self.patches:
            p.start()
            self.addCleanup(p.stop)
        kb_board._READY.clear()
        self.addCleanup(kb_board._READY.clear)
        self.addCleanup(self.close_connection)

    def close_connection(self):
        conn = getattr(self.store._LOCAL, "conn", None)
        if conn is not None:
            conn.close()
            self.store._LOCAL.conn = None


class ArticleStorageTests(_ArticleTestEnvironment):
    def test_old_database_migration_retains_plain_posts_with_empty_article(self):
        conn = sqlite3.connect(self.path)
        try:
            conn.execute(
                "CREATE TABLE kb_posts (id INTEGER PRIMARY KEY, kb_id TEXT, user_id TEXT, "
                "body TEXT, created_at INTEGER, deleted_at INTEGER, deleted_by TEXT)"
            )
            conn.execute("INSERT INTO kb_posts VALUES (1, '', 'old', 'old plain text', 1, NULL, NULL)")
            conn.commit()
        finally:
            conn.close()
        self.board._ensure()
        with self.store._get_conn() as conn:
            row = conn.execute("SELECT body, article FROM kb_posts WHERE id = 1").fetchone()
        self.assertEqual(tuple(row), ("old plain text", ""))

    def test_article_text_images_and_document_are_stored_together(self):
        from core import forum

        doc = article(
            paragraph("server truth"), {"type": "image", "attrs": {"hash": "0123456789abcdef", "caption": "caption"}}
        )
        self.store._init_db()
        post = self.board.add_post(
            "",
            "alice",
            "forged text",
            title="Title",
            cat="exp",
            limit=20000,
            images="ffffffffffffffff",
            allow_empty=True,
            article=doc,
        )
        row = forum.get_topic(post["id"])
        self.assertEqual(row["body"], "server truth\ncaption")
        self.assertEqual(row["images"], "0123456789abcdef")
        self.assertEqual(json.loads(row["article"]), doc)
        results, _ = forum.list_topics(q="server truth")
        self.assertEqual([p["id"] for p in results], [post["id"]])
        self.assertNotIn("article", results[0])

    def test_legacy_board_and_replies_keep_their_300_character_limit(self):
        self.store._init_db()
        self.assertEqual(self.board.TOPIC_LEN, 20000)
        post = self.board.add_post("", "alice", "legacy", title="Title", cat="exp", allow_empty=True)
        reply = self.board.add_post("", "bob", "reply", reply_to=post["id"])
        self.assertEqual(reply["body"], "reply")
        for kwargs in ({}, {"reply_to": post["id"]}):
            with self.assertRaises(ValueError):
                self.board.add_post("", "carol", "x" * 301, **kwargs)
        for kwargs in ({}, {"reply_to": post["id"], "cat": "exp"}):
            with self.assertRaises(ValueError):
                self.board.add_post("", "carol", "x", article=article(paragraph()), **kwargs)

    def test_invalid_document_does_not_insert_partial_post(self):
        self.store._init_db()
        with self.assertRaises(ValueError):
            self.board.add_post("", "alice", "body", title="Title", cat="exp", article=article({"type": "script"}))
        with self.store._get_conn() as conn:
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM kb_posts").fetchone()[0], 0)


class ArticleApiTests(_ArticleTestEnvironment):
    """Exercise the real forum router/storage without importing the LLM stack.

    Only the unrelated knowledge-library gateway and shared author/floor views are
    substituted. A private module name avoids changing other API tests' imports.
    """

    def setUp(self):
        super().setUp()
        from fastapi import FastAPI
        from fastapi.testclient import TestClient

        self.store._init_db()
        shared = types.ModuleType("api.kb")
        shared._board_authors = lambda rows: {p["user_id"]: {"name": p["user_id"]} for p in rows}
        shared._post_view = lambda post, *args: post
        pipelines = types.ModuleType("kb.pipelines")
        pipelines.owner_of = lambda key: None
        spec = importlib.util.spec_from_file_location(
            "_forum_article_test_api", Path(__file__).parents[1] / "api" / "forum.py"
        )
        self.api = importlib.util.module_from_spec(spec)
        with patch.dict(sys.modules, {"api.kb": shared, "kb.pipelines": pipelines}):
            spec.loader.exec_module(self.api)
        self.api._is_admin = lambda uid: False
        self.mentions = []

        async def mentions(body, uid, post_id):
            self.mentions.append(body)

        self.api._resolve_mentions = mentions
        app = FastAPI()
        app.include_router(self.api.router, prefix="/api/forum")
        app.dependency_overrides[self.api.anon_uid] = lambda: "article_tester"
        self.client = TestClient(app)
        self.client.__enter__()
        self.addCleanup(self.client.__exit__, None, None, None)

    def create(self, **kwargs):
        return self.client.post("/api/forum/topics", json={"title": "学习经验", "cat": "exp", **kwargs})

    def test_api_derives_excerpt_mentions_images_and_returns_detail_document_only(self):
        doc = article(paragraph("@alice actual document"))
        response = self.create(article=doc, body="forged body", images=["not-a-hash"], tags=["微积分", "复习"])
        self.assertEqual(response.status_code, 200, response.text)
        topic = response.json()["topic"]
        self.assertEqual(topic["excerpt"], "@alice actual document")
        self.assertEqual(topic["images"], [])
        self.assertEqual(topic["tags"], ["微积分", "复习"])
        self.assertNotIn("article", topic)
        self.assertEqual(self.mentions, ["@alice actual document"])
        detail = self.client.get(f"/api/forum/topics/{topic['id']}").json()
        self.assertEqual(detail["article"], doc)
        self.assertNotIn("article", detail["topic"])
        listing = self.client.get("/api/forum/topics").json()
        self.assertNotIn("article", listing["posts"][0])

    def test_missing_article_image_is_rejected_before_insertion(self):
        doc = article({"type": "image", "attrs": {"hash": "0123456789abcdef"}})
        response = self.create(article=doc)
        self.assertEqual(response.status_code, 404, response.text)
        with self.store._get_conn() as conn:
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM kb_posts").fetchone()[0], 0)

    def test_existing_article_images_are_indexed_once_in_document_order(self):
        from PIL import Image

        image_dir = Path(self.tmp.name) / "forum_img"
        image_dir.mkdir()
        hashes = ["0123456789abcdef", "fedcba9876543210"]
        for hash_ in hashes:
            Image.new("RGB", (20, 10)).save(image_dir / f"{hash_}.webp", "WEBP")
        nodes = [{"type": "image", "attrs": {"hash": hash_, "caption": hash_}} for hash_ in [*hashes, hashes[0]]]
        doc = article(*nodes)
        response = self.create(article=doc, body="forged", images=[])
        self.assertEqual(response.status_code, 200, response.text)
        topic = response.json()["topic"]
        self.assertEqual(topic["images"], hashes)
        self.assertEqual(self.mentions, ["\n".join([*hashes, hashes[0]])])
        detail = self.client.get(f"/api/forum/topics/{topic['id']}").json()
        self.assertEqual(detail["article"], doc)

    def test_removed_detail_never_exposes_article_or_text(self):
        response = self.create(article=article(paragraph("private removed text")))
        self.assertEqual(response.status_code, 200, response.text)
        pid = response.json()["topic"]["id"]
        with self.store._get_conn() as conn:
            conn.execute("UPDATE kb_posts SET status = 'removed' WHERE id = ?", (pid,))
        detail = self.client.get(f"/api/forum/topics/{pid}").json()
        self.assertTrue(detail["removed"])
        self.assertEqual(detail["body"], "")
        self.assertIsNone(detail.get("article"))
        self.assertNotIn("private removed text", json.dumps(detail))

    def test_long_topics_and_legacy_detail_work_but_oversized_replies_are_rejected(self):
        response = self.create(body="x" * 20000)
        self.assertEqual(response.status_code, 200, response.text)
        pid = response.json()["topic"]["id"]
        detail = self.client.get(f"/api/forum/topics/{pid}").json()
        self.assertIsNone(detail.get("article"))
        response = self.client.post(f"/api/forum/topics/{pid}/replies", json={"body": "x" * 301})
        self.assertEqual(response.status_code, 400, response.text)
        self.assertEqual(self.create(body="x" * 20001).status_code, 400)


if __name__ == "__main__":
    unittest.main()
