"""Construct typed reference data before serializing any CSV for the agent."""

import csv
import io
import json
from random import Random

from .suite import Expectations, Task

FAMILIES = ("headers", "rows", "comma", "quotes", "unicode", "empty", "numeric", "multiline")
_WORDS = ("cedar", "birch", "olive", "maple", "willow", "pine", "elm", "oak")


def _records(family: str, a: str, b: str, number: int) -> tuple[list[dict[str, str]], object]:
    """Pair each reference with a plausible faulty conversion for the grader to reject."""
    batch = f"B{number}"
    match family:
        case "headers":
            return (
                [{"Batch ID": batch, "item-A": a, "item-B": b}],
                [{"batch_id": batch, "item_a": a, "item_b": b}],
            )
        case "rows":
            first, second = {"batch": batch, "item": a}, {"batch": batch, "item": b}
            return [first, second, first], [first, second]
        case "comma":
            value, wrong = f"{a}, {b}", a
        case "quotes":
            value, wrong = f'{a} "{b}"', f"{a} {b}"
        case "unicode":
            value, wrong = f"{a} → {b} · 東京", f"{a} ? {b} · ??"
        case "empty":
            return (
                [{"batch": batch, "item": a, "alias": "", "group": b, "note": ""}],
                [{"batch": batch, "item": a, "group": b}],
            )
        case "numeric":
            return (
                [{"item": a, "group": b, "code": f"00{number}"}],
                [{"item": a, "group": b, "code": number}],
            )
        case "multiline":
            value, wrong = f"{a}\n{b}", f"{a} {b}"
        case _:
            raise ValueError("Unknown CSV scenario family.")
    return [{"batch": batch, "note": value}], [{"batch": batch, "note": wrong}]


def build_csv(family: str, seed: int, zh: bool, *, words: list[str] | None = None) -> Task:
    if type(seed) is not int or not 0 <= seed < 2**31:
        raise ValueError("CSV seed must be in the range 0..2147483647.")
    rng = Random(f"{family}:{seed}")
    nouns = rng.sample(_WORDS, 2) if words is None else words
    if (
        len(nouns) != 2
        or any(not w.strip() or not w.isprintable() or "," in w or '"' in w for w in nouns)
        or nouns[0].casefold() == nouns[1].casefold()
    ):
        raise ValueError("Expected two distinct words for CSV data.")
    a, b = nouns
    records, mistake = _records(family, a, b, rng.randrange(1000, 10000))
    output = io.StringIO(newline="")
    writer = csv.DictWriter(output, fieldnames=records[0].keys(), lineterminator="\n")
    writer.writeheader()
    writer.writerows(records)
    data = output.getvalue().removesuffix("\n")
    if list(csv.DictReader(io.StringIO(data, newline=""), strict=True)) != records:
        raise ValueError("Could not reproduce reference records from CSV.")

    expect = Expectations(json_equals=[dict(record) for record in records])
    correct = expect.grade(json.dumps(records), {})
    faulty = expect.grade(json.dumps(mistake), {})
    if correct != {"json_equals": True} or faulty != {"json_equals": False}:
        raise ValueError("CSV grader failed its reference and negative check.")
    request = (
        "将 CSV 按原始行序转换为 JSON 对象数组，每行一个对象。以原始表头为键，"
        "所有字段保留原字符串，包括空字符串。只输出 JSON。"
        if zh
        else "Convert the CSV to a JSON array with one object per row, in order. "
        "Use the exact headers as keys. Keep all values as strings, including empty strings. "
        "Return only JSON."
    )
    return Task(id=f"csv-{family}", prompt=f"{request}\n\n{data}", expect=expect)
