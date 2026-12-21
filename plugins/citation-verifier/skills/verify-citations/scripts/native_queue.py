"""Serialize native review handoffs so live completions reach disk before turnover."""
import json
from pathlib import Path
from uuid import uuid4

import model_review as review


def read(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def save_new(path, value):
    with Path(path).open("x", encoding="utf-8") as output:
        json.dump(value, output, ensure_ascii=False, indent=2)
        output.write("\n")


def marker(path):
    return Path(path).resolve().parent / ".pending-native.json"


def prepare(draft, stage, out, *options):
    lock = marker(draft)
    try:
        save_new(lock, {"request": str(Path(out).resolve())})
    except FileExistsError:
        raise ValueError(f"Finish recording the current reviewer first. See {lock}") from None
    try:
        request = review.prepare_native(draft, stage, out, *options)
    except Exception:
        lock.unlink()
        raise
    return request


def check_request(path, lock):
    if read(lock)["request"] != str(Path(path).resolve()):
        raise ValueError("A different request is pending. Capture and verify that request first.")


def capture(path, spawn_result, snapshot, out, answer=None):
    check_request(path, marker(path))
    request = read(path)
    if not isinstance(snapshot, dict) or not isinstance(snapshot.get("agents"), list):
        raise ValueError("Expected a list_agents snapshot.")
    if len(snapshot["agents"]) != 1:
        raise ValueError("Supply only the matching reviewer using the exact path prefix.")
    record = {"input_file": request["input_file"], "spawn_arguments": request["spawn_arguments"],
              "spawn_result": spawn_result, "completion_snapshot": snapshot}
    prompt = Path(request["input_file"]).read_text(encoding="utf-8")
    name, response = review.parse_native(record, prompt)
    if answer is not None and response != read(answer):
        raise ValueError("Completion differs from the separate reviewer response. Recheck the live entry.")
    save_new(out, record)
    return {"saved": str(out), "reviewer": name, "judgments": len(response["rows"])}


def commit(draft, path, record, out):
    lock = marker(draft)
    pending = lock.exists()
    if pending:
        check_request(path, lock)
    if pending and Path(out).exists():
        # A crash may occur after writing the reviewed draft but before releasing
        # the marker. Only a byte-matched capture and exact replay can resume.
        request = read(path)
        prompt = Path(request["input_file"]).read_text(encoding="utf-8")
        name, response = review.parse_native(read(record), prompt)
        saved = read(out)
        first = next((r for r in saved if r["id"] == response["rows"][0]["id"]), {})
        judgment = first if request["stage"] == "first" else first.get("second_pass", {})
        if not judgment.get("execution_file") or Path(out).resolve().parent != lock.parent:
            raise ValueError("Existing output is unrelated to this pending request.")
        artifacts = (lock.parent / judgment["execution_file"]).parent
        receipt = read(artifacts / "receipt.json")
        original = read(draft)
        review.merge_native(original, response, receipt, artifacts)
        if (original != saved or receipt["thread_id"] != name or receipt["stage"] != request["stage"]
                or read(artifacts / "request.json") != request
                or (artifacts / "native_record.json").read_bytes() != Path(record).read_bytes()):
            raise ValueError("Existing output differs from the pending review. Preserve both.")
    else:
        receipt = review.import_native(draft, path, record, out)
    # Reopen the actual draft and all saved receipts before permitting another dispatch.
    plan = review.preflight(out)
    completed = plan["stages"][receipt["stage"]]["completed"]
    if not set(read(path).get("pair_ids", [])).issubset(completed):
        raise ValueError("Incomplete on-disk verification. Preserve this request and investigate.")
    if pending:
        check_request(path, lock)
        lock.unlink()
    return receipt


def abandon(path, reason):
    lock = marker(path)
    check_request(path, lock)
    if not reason.strip():
        raise ValueError("Describe why the completion cannot be saved.")
    note = lock.with_name("abandoned-" + uuid4().hex + ".json")
    save_new(note, {**read(lock), "reason": reason, "status": "unverified"})
    lock.unlink()
    return {"saved": str(note), "status": "unverified"}
