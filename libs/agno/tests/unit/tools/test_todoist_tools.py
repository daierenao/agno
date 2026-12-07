"""Unit tests for TodoistTools class."""

import inspect
import json
from datetime import date, datetime, timezone
from typing import Any, Callable, Dict, List, Tuple
from unittest.mock import Mock, patch

import pytest

# Check if todoist_api_python can be imported without errors
# The library may be installed but have broken dependencies (dataclass_wizard)
try:
    import httpx
    import todoist_api_python.api  # noqa: F401
    from todoist_api_python.api import TodoistAPI

    TODOIST_AVAILABLE = True
except (ImportError, ModuleNotFoundError):
    TODOIST_AVAILABLE = False

# Skip entire module if todoist is not properly available
if not TODOIST_AVAILABLE:
    pytest.skip("todoist-api-python not available or has broken dependencies", allow_module_level=True)

from agno.tools.todoist import TodoistTools

# Injecting an httpx client is only possible with todoist-api-python >= 4.
_HTTPX_CLIENT_SUPPORTED = "client" in inspect.signature(TodoistAPI.__init__).parameters
requires_httpx_client = pytest.mark.skipif(
    not _HTTPX_CLIENT_SUPPORTED,
    reason="todoist-api-python >= 4 required (httpx client injection)",
)


def _make_mock_task(task_id: str, **overrides: Any) -> Mock:
    """Build a mock that quacks like a `todoist-api-python` task."""
    task = Mock()
    task.id = task_id
    task.content = f"Task {task_id}"
    task.description = "Test Description"
    task.project_id = "project_1"
    task.section_id = None
    task.parent_id = None
    task.order = 1
    task.priority = 1
    task.url = f"https://todoist.com/task/{task_id}"
    task.comment_count = 0
    task.creator_id = "user_1"
    task.created_at = "2024-01-01T10:00:00Z"
    task.labels = []
    task.due = None
    for key, value in overrides.items():
        setattr(task, key, value)
    return task


def _task_payload(task_id: int) -> Dict[str, Any]:
    """Task payload exactly as returned by the Todoist REST API (v1)."""
    return {
        "id": str(task_id),
        "content": f"Task {task_id}",
        "description": "",
        "project_id": "p1",
        "section_id": None,
        "parent_id": None,
        "labels": [],
        "priority": 1,
        "due": None,
        "deadline": None,
        "duration": None,
        "collapsed": False,
        "child_order": task_id,
        "responsible_uid": None,
        "assigned_by_uid": None,
        "completed_at": None,
        "added_by_uid": "u1",
        "added_at": "2026-12-01T10:00:00.000000Z",
        "updated_at": "2026-12-01T10:00:00.000000Z",
    }


def _project_payload(project_id: int) -> Dict[str, Any]:
    """Project payload exactly as returned by the Todoist REST API (v1)."""
    return {
        "id": f"p{project_id}",
        "name": f"Project {project_id}",
        "description": "",
        "child_order": project_id,
        "color": "red",
        "collapsed": False,
        "shared": False,
        "is_favorite": False,
        "is_archived": False,
        "can_assign_tasks": False,
        "view_style": "list",
        "created_at": "2026-12-01T10:00:00Z",
        "updated_at": "2026-12-01T10:00:00Z",
    }


def _make_real_tools(handler: Callable[[httpx.Request], httpx.Response]) -> TodoistTools:
    """Build TodoistTools on top of the real client with a fake HTTP transport."""
    api = TodoistAPI("test_token", client=httpx.Client(transport=httpx.MockTransport(handler)))
    with patch("agno.tools.todoist.TodoistAPI") as mock_api_cls:
        mock_api_cls.return_value = api
        with patch.dict("os.environ", {"TODOIST_API_TOKEN": "test_token"}):
            return TodoistTools()


def _paged_handler(
    requests: List[Tuple[str, str, str]],
    tasks: List[List[Dict[str, Any]]],
    projects: List[List[Dict[str, Any]]],
    updated_task: Dict[str, Any],
) -> Callable[[httpx.Request], httpx.Response]:
    """Fake Todoist server: serves the given task/project pages and records requests."""

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append((request.method, str(request.url), request.content.decode()))
        if request.method == "POST":
            return httpx.Response(200, json=updated_task)
        if request.url.path.endswith("/projects"):
            page = int(request.url.params.get("cursor", "0"))
            next_cursor = str(page + 1) if page + 1 < len(projects) else None
            return httpx.Response(200, json={"results": projects[page], "next_cursor": next_cursor})
        page = int(request.url.params.get("cursor", "0"))
        next_cursor = str(page + 1) if page + 1 < len(tasks) else None
        return httpx.Response(200, json={"results": tasks[page], "next_cursor": next_cursor})

    return handler


@pytest.fixture
def mock_todoist_api():
    """Create a mock Todoist API client."""
    with patch("agno.tools.todoist.TodoistAPI") as mock_api:
        mock_client = Mock()
        mock_api.return_value = mock_client
        yield mock_client


@pytest.fixture
def todoist_tools(mock_todoist_api):
    """Create TodoistTools instance with mocked API."""
    with patch.dict("os.environ", {"TODOIST_API_TOKEN": "test_token"}):
        tools = TodoistTools()
        tools.api = mock_todoist_api
        return tools


def test_init_with_api_token():
    """Test initialization with provided API token."""
    with patch("agno.tools.todoist.TodoistAPI") as mock_api:
        with patch.dict("os.environ", {"TODOIST_API_TOKEN": "test_token"}):
            TodoistTools(api_token="test_token")
            mock_api.assert_called_once_with("test_token")


def test_init_with_env_var():
    """Test initialization with environment variable."""
    with patch("agno.tools.todoist.TodoistAPI") as mock_api:
        with patch.dict("os.environ", {"TODOIST_API_TOKEN": "env_token"}):
            TodoistTools()
            mock_api.assert_called_once_with("env_token")


def test_init_without_token():
    """Test initialization without API token."""
    with patch.dict("os.environ", clear=True):
        with pytest.raises(ValueError, match="TODOIST_API_TOKEN not set"):
            TodoistTools()


def test_init_with_selective_tools(mock_todoist_api):
    """Test initialization with only selected tools."""
    with patch.dict("os.environ", {"TODOIST_API_TOKEN": "test_token"}):
        tools = TodoistTools(
            include_tools=["create_task", "update_task", "get_active_tasks"],
        )

        assert "create_task" in [func.name for func in tools.functions.values()]
        assert "get_task" not in [func.name for func in tools.functions.values()]
        assert "update_task" in [func.name for func in tools.functions.values()]
        assert "close_task" not in [func.name for func in tools.functions.values()]


def test_update_task_signature_is_unchanged(todoist_tools):
    """`section_id` stays part of the public signature (out of scope for this fix)."""
    parameters = inspect.signature(todoist_tools.update_task).parameters
    assert "section_id" in parameters


def test_create_task_success(todoist_tools, mock_todoist_api):
    """Test successful task creation."""
    mock_task = _make_mock_task(
        "123",
        content="Test Task",
        priority=4,
        labels=["test_label"],
        due=Mock(date="2024-01-02", string="tomorrow at 10:00", timezone="UTC"),
    )
    mock_todoist_api.add_task.return_value = mock_task

    result = todoist_tools.create_task(
        content="Test Task", project_id="project_1", due_string="tomorrow at 10:00", priority=4, labels=["test_label"]
    )

    result_data = json.loads(result)
    assert result_data["id"] == "123"
    assert result_data["content"] == "Test Task"
    assert result_data["priority"] == 4
    assert result_data["due"]["string"] == "tomorrow at 10:00"


def test_create_task_with_due_date(todoist_tools, mock_todoist_api):
    """Test creating a task with due date."""
    mock_task = _make_mock_task(
        "123",
        due=Mock(date="2024-01-02", string="tomorrow at 10:00", lang=None, is_recurring=False, timezone="UTC"),
    )
    mock_todoist_api.add_task.return_value = mock_task

    result = todoist_tools.create_task(content="Test Task", due_string="tomorrow at 10:00")

    result_data = json.loads(result)
    assert result_data["due"]["date"] == "2024-01-02"
    assert result_data["due"]["string"] == "tomorrow at 10:00"


def test_create_task_with_labels(todoist_tools, mock_todoist_api):
    """Test creating a task with labels."""
    mock_todoist_api.add_task.return_value = _make_mock_task("123", labels=["work", "important"])

    result = todoist_tools.create_task(content="Test Task", labels=["work", "important"])

    result_data = json.loads(result)
    assert "work" in result_data["labels"]
    assert "important" in result_data["labels"]


def test_get_task_success(todoist_tools, mock_todoist_api):
    """Test successful task retrieval."""
    mock_todoist_api.get_task.return_value = _make_mock_task("123")

    result = todoist_tools.get_task("123")
    result_data = json.loads(result)

    assert result_data["id"] == "123"
    mock_todoist_api.get_task.assert_called_once_with("123")


def test_update_task_success(todoist_tools, mock_todoist_api):
    """Test successful task update when the client returns a bool (todoist-api-python 2.x)."""
    mock_todoist_api.update_task.return_value = True

    result = todoist_tools.update_task("123", content="Updated Task")
    result_data = json.loads(result)

    assert result_data["success"] is True
    mock_todoist_api.update_task.assert_called_once_with(task_id="123", content="Updated Task")


def test_update_task_success_when_client_returns_task(todoist_tools, mock_todoist_api):
    """Test update_task reports success when the client returns the updated Task (3.x+)."""
    mock_todoist_api.update_task.return_value = _make_mock_task("123", content="Updated Task")

    result = todoist_tools.update_task("123", content="Updated Task")
    result_data = json.loads(result)

    assert result_data == {"success": True}
    mock_todoist_api.update_task.assert_called_once_with(task_id="123", content="Updated Task")


def test_update_task_success_when_client_returns_none(todoist_tools, mock_todoist_api):
    """Test update_task does not report success when the client returns nothing."""
    mock_todoist_api.update_task.return_value = None

    result = todoist_tools.update_task("123", content="Updated Task")

    assert json.loads(result) == {"success": False}


def test_update_task_parses_due_date_string(todoist_tools, mock_todoist_api):
    """`due_date` must be a `date` object before it reaches the client."""
    mock_todoist_api.update_task.return_value = _make_mock_task("123")

    result = todoist_tools.update_task("123", due_date="2026-12-24")

    assert json.loads(result) == {"success": True}
    mock_todoist_api.update_task.assert_called_once_with(task_id="123", due_date=date(2026, 12, 24))


def test_update_task_parses_due_datetime_string(todoist_tools, mock_todoist_api):
    """`due_datetime` must be a `datetime` object, with `Z` normalised to UTC."""
    mock_todoist_api.update_task.return_value = _make_mock_task("123")

    result = todoist_tools.update_task("123", due_datetime="2026-12-24T10:00:00Z")

    assert json.loads(result) == {"success": True}
    mock_todoist_api.update_task.assert_called_once_with(
        task_id="123", due_datetime=datetime(2026, 12, 24, 10, 0, tzinfo=timezone.utc)
    )


def test_update_task_accepts_date_objects(todoist_tools, mock_todoist_api):
    """`date`/`datetime` instances are passed through untouched."""
    mock_todoist_api.update_task.return_value = _make_mock_task("123")

    due_date = date(2026, 12, 24)
    due_datetime = datetime(2026, 12, 24, 10, 0)

    result = todoist_tools.update_task("123", due_date=due_date, due_datetime=due_datetime)  # type: ignore[arg-type]

    assert json.loads(result) == {"success": True}
    mock_todoist_api.update_task.assert_called_once_with(task_id="123", due_date=due_date, due_datetime=due_datetime)


def test_update_task_invalid_due_date_returns_error(todoist_tools, mock_todoist_api):
    """An unparsable `due_date` returns an error instead of raising."""
    result = todoist_tools.update_task("123", due_date="not-a-date")

    result_data = json.loads(result)
    assert "error" in result_data
    mock_todoist_api.update_task.assert_not_called()


def test_update_task_error_handling(todoist_tools, mock_todoist_api):
    """Test that API errors are reported as JSON."""
    mock_todoist_api.update_task.side_effect = Exception("API Error")

    result = todoist_tools.update_task("123", content="Updated Task")

    assert json.loads(result)["error"] == "API Error"


def test_close_task_success(todoist_tools, mock_todoist_api):
    """Test successful task closure."""
    mock_todoist_api.complete_task.return_value = True

    result = todoist_tools.close_task("123")
    result_data = json.loads(result)

    assert result_data["success"] is True
    mock_todoist_api.complete_task.assert_called_once_with("123")


def test_delete_task_success(todoist_tools, mock_todoist_api):
    """Test successful task deletion."""
    mock_todoist_api.delete_task.return_value = True

    result = todoist_tools.delete_task("123")
    result_data = json.loads(result)

    assert result_data["success"] is True
    mock_todoist_api.delete_task.assert_called_once_with("123")


def test_get_active_tasks_success(todoist_tools, mock_todoist_api):
    """Test successful retrieval of active tasks."""
    mock_todoist_api.get_tasks.return_value = [[_make_mock_task("123"), _make_mock_task("456")]]

    result = todoist_tools.get_active_tasks()
    result_data = json.loads(result)

    assert len(result_data) == 2
    assert result_data[0]["id"] == "123"
    assert result_data[1]["id"] == "456"


def test_get_active_tasks_flattens_all_pages(todoist_tools, mock_todoist_api):
    """Every page returned by the client must be included, not just the first."""
    mock_todoist_api.get_tasks.return_value = [
        [_make_mock_task("1"), _make_mock_task("2")],
        [_make_mock_task("3")],
        [_make_mock_task("4")],
    ]

    result_data = json.loads(todoist_tools.get_active_tasks())

    assert [task["id"] for task in result_data] == ["1", "2", "3", "4"]


def test_get_active_tasks_handles_flat_and_empty_results(todoist_tools, mock_todoist_api):
    """A flat list (older clients) and an empty iterator both work."""
    mock_todoist_api.get_tasks.return_value = [_make_mock_task("1")]
    assert [task["id"] for task in json.loads(todoist_tools.get_active_tasks())] == ["1"]

    mock_todoist_api.get_tasks.return_value = iter([])
    assert json.loads(todoist_tools.get_active_tasks()) == []


def test_get_projects_success(todoist_tools, mock_todoist_api):
    """Test successful retrieval of projects."""
    mock_project1 = Mock()
    mock_project1.__dict__ = {"id": "1", "name": "Project 1"}
    mock_project2 = Mock()
    mock_project2.__dict__ = {"id": "2", "name": "Project 2"}

    mock_todoist_api.get_projects.return_value = [[mock_project1, mock_project2]]

    result = todoist_tools.get_projects()
    result_data = json.loads(result)

    assert len(result_data) == 2
    assert result_data[0]["id"] == "1"
    assert result_data[1]["name"] == "Project 2"


def test_get_projects_flattens_all_pages(todoist_tools, mock_todoist_api):
    """Every project page must be included, not just the first."""
    page_one = Mock()
    page_one.__dict__ = {"id": "1", "name": "Project 1"}
    page_two = Mock()
    page_two.__dict__ = {"id": "2", "name": "Project 2"}

    mock_todoist_api.get_projects.return_value = iter([[page_one], [page_two]])

    result_data = json.loads(todoist_tools.get_projects())

    assert [project["id"] for project in result_data] == ["1", "2"]


def test_error_handling(todoist_tools, mock_todoist_api):
    """Test error handling in various methods."""
    mock_todoist_api.add_task.side_effect = Exception("API Error")
    result = todoist_tools.create_task(content="Test Task")
    assert json.loads(result)["error"] == "API Error"

    mock_todoist_api.get_task.side_effect = Exception("Not Found")
    result = todoist_tools.get_task("123")
    assert json.loads(result)["error"] == "Not Found"

    mock_todoist_api.get_tasks.side_effect = Exception("API Error")
    result = todoist_tools.get_active_tasks()
    assert json.loads(result)["error"] == "API Error"

    mock_todoist_api.get_projects.side_effect = Exception("API Error")
    result = todoist_tools.get_projects()
    assert json.loads(result)["error"] == "API Error"


# ---------------------------------------------------------------------------
# Real `todoist-api-python` client over `httpx.MockTransport` (issue #12208)
# ---------------------------------------------------------------------------


@requires_httpx_client
def test_real_client_get_projects_flattens_pages():
    """`get_projects` returns every project across pages (was: 'list' has no __dict__)."""
    requests: List[Tuple[str, str, str]] = []
    tools = _make_real_tools(
        _paged_handler(
            requests,
            tasks=[],
            projects=[[_project_payload(1), _project_payload(2)], [_project_payload(3)]],
            updated_task=_task_payload(1),
        )
    )

    result = tools.get_projects()
    projects = json.loads(result)

    assert [project["id"] for project in projects] == ["p1", "p2", "p3"]
    assert projects[0]["name"] == "Project 1"
    assert len([request for request in requests if "/projects" in request[1]]) == 2


@requires_httpx_client
def test_real_client_get_active_tasks_flattens_pages():
    """Exact reproducer from #12208: tasks on page 2 must not be dropped."""
    requests: List[Tuple[str, str, str]] = []
    tools = _make_real_tools(
        _paged_handler(
            requests,
            tasks=[[_task_payload(1), _task_payload(2)], [_task_payload(3)]],
            projects=[],
            updated_task=_task_payload(1),
        )
    )

    result = tools.get_active_tasks()

    assert [task["id"] for task in json.loads(result)] == ["1", "2", "3"]


@requires_httpx_client
def test_real_client_get_active_tasks_empty():
    """An account without active tasks returns an empty list, not an IndexError."""
    tools = _make_real_tools(
        _paged_handler([], tasks=[[]], projects=[[]], updated_task=_task_payload(1)),
    )

    assert json.loads(tools.get_active_tasks()) == []


@requires_httpx_client
def test_real_client_update_task_returns_success():
    """`update_task` reports success even though the client returns a Task object."""
    requests: List[Tuple[str, str, str]] = []
    tools = _make_real_tools(
        _paged_handler(requests, tasks=[[]], projects=[[]], updated_task=_task_payload(1)),
    )

    result = tools.update_task("1", content="New name")

    assert json.loads(result) == {"success": True}
    post_requests = [request for request in requests if request[0] == "POST"]
    assert len(post_requests) == 1
    assert post_requests[0][1].endswith("/tasks/1")
    assert json.loads(post_requests[0][2]) == {"content": "New name"}


@requires_httpx_client
def test_real_client_update_task_due_date_string():
    """A `due_date` string is converted to a date before being sent."""
    requests: List[Tuple[str, str, str]] = []
    tools = _make_real_tools(
        _paged_handler(requests, tasks=[[]], projects=[[]], updated_task=_task_payload(1)),
    )

    result = tools.update_task("1", due_date="2026-12-24")

    assert json.loads(result) == {"success": True}
    assert json.loads([request for request in requests if request[0] == "POST"][0][2]) == {"due_date": "2026-12-24"}


@requires_httpx_client
def test_real_client_update_task_due_datetime_string():
    """A `due_datetime` string (including a trailing `Z`) is converted before being sent."""
    requests: List[Tuple[str, str, str]] = []
    tools = _make_real_tools(
        _paged_handler(requests, tasks=[[]], projects=[[]], updated_task=_task_payload(1)),
    )

    result = tools.update_task("1", due_datetime="2026-12-24T10:00:00Z")

    assert json.loads(result) == {"success": True}
    assert json.loads([request for request in requests if request[0] == "POST"][0][2]) == {
        "due_datetime": "2026-12-24T10:00:00Z"
    }


@requires_httpx_client
def test_real_client_update_task_http_error_returns_error():
    """A failed request is reported as an error and does not raise."""

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(400, json={"error": "Bad Request"})

    tools = _make_real_tools(handler)

    result = tools.update_task("1", content="New name")

    assert "error" in json.loads(result)


@requires_httpx_client
def test_real_client_get_active_tasks_http_error_returns_error():
    """A failed `get_tasks` request is reported as an error and does not raise."""

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(500, json={"error": "Server Error"})

    tools = _make_real_tools(handler)

    assert "error" in json.loads(tools.get_active_tasks())
