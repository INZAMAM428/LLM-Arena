"""Versioned short-answer tasks. No model output is ever executed."""

import hashlib
import json
import re
from decimal import Decimal

CASES = {
    "Arithmetic": [
        ("What is 17 plus 26?", "43"),
        ("Compute 14 times 13.", "182"),
        (
            "A train travels 180 km in 3 hours. What is its speed in km/h? Give just the number.",
            "60",
        ),
        (
            "A jacket costs 80 dollars and is marked down by 15 percent. Give only the new price in dollars.",
            "68",
        ),
        ("Compute 7 + 4 * 6 - 8 / 2.", "27"),
        ("Find the median of 14, 2, 7, 1, 9, 20.", "8"),
    ],
    "Reasoning": [
        (
            "All wugs are red. No red objects are square. Can a wug be square? Answer yes or no.",
            "no",
        ),
        (
            "Aria finished before Ben. Ben finished before Chi. Who finished last?",
            "Chi",
        ),
        ("If today is Monday, what day will it be 10 days from now?", "Thursday"),
        (
            "The light is on if and only if switch A is on. The light is off. Is A on? Answer yes or no.",
            "no",
        ),
        (
            "Mina has twice as many coins as Jo. Together they have 21. How many coins does Mina have?",
            "14",
        ),
        (
            "Only one of two boxes contains a key. It is not in the red box. The other box is blue. Give its color.",
            "blue",
        ),
    ],
    "Python": [
        ("What does Python print?\nprint(19 % 4)", "3"),
        ("What does Python print?\nprint('starlight'[1:4])", "tar"),
        ("What does Python print?\nprint(sum(range(1, 8, 2)))", "16"),
        ("What does Python print?\na = [1, 2]\nb = a\nb.append(5)\nprint(len(a))", "3"),
        ("What does Python print?\nprint(len(set('banana')))", "3"),
        ("What does Python print?\nprint(2 ** 3 ** 2)", "512"),
    ],
    "Grounding": [
        (
            "Record: Order 81 shipped by rail on Tuesday. Which day did it ship?",
            "Tuesday",
        ),
        (
            "Record: Ema owns a red bicycle. What year did she buy it? Reply UNKNOWN if missing.",
            "UNKNOWN",
        ),
        (
            "Record: Room A has 12 seats. Room B has 8. How many seats does room B have?",
            "8",
        ),
        (
            "Record: The train departs at 09:10. What is the arrival time? Reply UNKNOWN if missing.",
            "UNKNOWN",
        ),
        ("Record: The project lead was Kim. Jo replaced Kim. Who leads now?", "Jo"),
        (
            "Record: Library opens at noon on Fridays. What is its Sunday opening time? Reply UNKNOWN if missing.",
            "UNKNOWN",
        ),
    ],
    "Structured output": [
        (
            "Return a JSON array of these numbers in ascending order: 8, 1, 5.",
            [1, 5, 8],
        ),
        ("Return a JSON object with key city and string value Lima.", {"city": "Lima"}),
        (
            "Return this record as JSON with keys name and age. Name: Ali. Age: 23 (number).",
            {"name": "Ali", "age": 23},
        ),
        (
            'Return a JSON array containing the first two words of "rain over mountains".',
            ["rain", "over"],
        ),
        (
            "Return a JSON object with one key active set to the boolean false.",
            {"active": False},
        ),
        (
            "Return a JSON array of the even numbers from 1 to 8 inclusive in ascending order.",
            [2, 4, 6, 8],
        ),
    ],
}
SYSTEM = "Respond with only the requested answer. Do not include explanation, units, markdown or labels. Use the supplied record alone for record questions."
TASKS = [
    {
        "id": f"{group[:3].lower()}-{i:02}",
        "category": group,
        "prompt": prompt,
        "expected": answer,
    }
    for group, items in CASES.items()
    for i, (prompt, answer) in enumerate(items, 1)
]


def canonical(x):
    return json.dumps(
        x, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False
    )


SUITE_HASH = hashlib.sha256(canonical([SYSTEM, TASKS]).encode()).hexdigest()


def unique(pairs):
    if len(dict(pairs)) != len(pairs):
        raise ValueError("Duplicate key")
    return dict(pairs)


def grade(response, expected):
    value = response.strip()
    if isinstance(expected, (dict, list)):
        try:
            return canonical(json.loads(value, object_pairs_hook=unique)) == canonical(
                expected
            )
        except (ValueError, RecursionError):
            return False
    value = value.removesuffix(".").strip()
    if re.fullmatch(r"-?\d+(?:\.\d+)?", expected):
        return bool(re.fullmatch(r"[-+]?\d+(?:\.\d+)?", value)) and Decimal(
            value
        ) == Decimal(expected)
    return value.casefold() == expected.casefold()
