"""Project confirmed mistakes from owned practice receipts. Never re-grade answers."""

import json

from core.practice_schema import PracticeAssessment, PracticeBatchItem, public_part, validate_draft


def _batch_items(raw):
    try:
        items = [PracticeBatchItem.model_validate(item) for item in json.loads(raw)]
    except (TypeError, ValueError):
        return {}
    by_question = {item.question_id: item for item in items}
    return by_question if len(by_question) == len(items) else {}


def preserve_batch(conn, artifact_id, revision, batch):
    if batch["state"] != "done":
        return
    for question_id, item in _batch_items(batch["items"]).items():
        conn.execute(
            """INSERT OR REPLACE INTO practice_saved_items(attempt_row, item)
               SELECT id, ? FROM practice_attempts
               WHERE artifact_id=? AND revision=? AND question_id=? ORDER BY id DESC LIMIT 1""",
            (item.model_dump_json(), artifact_id, revision, question_id),
        )


def _verdict(row, batch):
    """Conflicting or indeterminate reviews cannot establish a mistake."""
    reviews = []
    if row["review_status"] == "done":
        reviews.append(PracticeAssessment.model_validate_json(row["review"]))
    if row["state"] == "done":
        if row["question_id"] not in batch:
            return None
        reviews.append(batch[row["question_id"]])
    elif row["item"]:
        saved = PracticeBatchItem.model_validate_json(row["item"])
        if saved.question_id != row["question_id"]:
            return None
        reviews.append(saved)
    if any(review.verdict != "incorrect" for review in reviews):
        return None
    if row["correct"] != 0 and not reviews:
        return None
    return reviews[-1] if reviews else False


def collect_mistakes(conn, owner, row_id, before, limit):
    # Apply the cursor *after* selecting latest attempts, so older wrong answers
    # cannot reappear on later pages or through a stale detail URL.
    rows = conn.execute(
        """SELECT a.id,a.artifact_id,a.question_id,a.answer,a.correct,a.created_at,
                  a.review_status,a.review,b.state,b.items,s.item,p.conversation_id
           FROM practice_artifacts p
           JOIN conversations c ON c.id=p.conversation_id AND c.owner_id=:owner
           JOIN practice_attempts a ON a.artifact_id=p.artifact_id AND a.revision=p.revision
           LEFT JOIN practice_batch_reviews b ON b.artifact_id=p.artifact_id
           LEFT JOIN practice_saved_items s ON s.attempt_row=a.id
           WHERE p.owner_id=:owner AND (a.correct IS NULL OR a.correct=0)
             AND (:row_id IS NULL OR a.id=:row_id)
             AND (:before IS NULL OR a.id<:before)
             AND a.id=(SELECT MAX(x.id) FROM practice_attempts x WHERE x.artifact_id=a.artifact_id
                       AND x.revision=a.revision AND x.question_id=a.question_id)
           ORDER BY a.id DESC""",
        {"owner": owner, "row_id": row_id, "before": before},
    )
    result = []
    last = None
    for row in rows:
        try:
            if last != row["artifact_id"]:
                artifact = dict(
                    conn.execute(
                        "SELECT * FROM practice_artifacts WHERE artifact_id=? AND owner_id=?",
                        (row["artifact_id"], owner),
                    ).fetchone()
                )
                artifact["draft"] = json.loads(artifact["draft"])
                draft = validate_draft(artifact["draft"])
                questions = {q.question_id: q for q in draft.questions}
                batch = _batch_items(row["items"]) if row["state"] == "done" else {}
                last = row["artifact_id"]
            review = _verdict(row, batch)
            q = questions.get(row["question_id"])
            if review is None or q is None:
                continue
            entry = {
                "id": row["id"],
                "created_at": row["created_at"],
                "title": draft.title,
                "kind": q.kind,
                "prompt": q.prompt,
            }
            if row_id is not None:
                public = next(
                    item for item in public_part(artifact, [])["questions"] if item["question_id"] == q.question_id
                )
                entry.update(
                    options=public["options"],
                    images=public["images"],
                    diagram=public["diagram"],
                    answer=row["answer"],
                    conversation_id=row["conversation_id"],
                    references=q.answers
                    or [review.reference_answer if review and review.reference_answer else q.example_answer],
                    feedback=review.feedback if review else "",
                )
            result.append(entry)
            if len(result) > limit:
                break
        except (TypeError, ValueError):
            # A malformed legacy draft or review cannot establish a valid verdict.
            continue
    return result
