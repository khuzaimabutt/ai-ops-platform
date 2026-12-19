from pathlib import Path


def test_task_list_is_not_appended_as_an_array():
    """Node.append(array) turns the array into text ("[object HTMLDivElement]"); this broke the Tasks page once."""
    js = (Path(__file__).resolve().parent.parent / "web" / "app.js").read_text(encoding="utf-8")
    assert "list.append(...(" in js
    assert "list.append(tasks" not in js
