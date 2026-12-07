import json
from datetime import date, datetime
from os import getenv
from typing import Any, Dict, List, Optional

from agno.tools import Toolkit
from agno.utils.log import log_error, logger

try:
    from todoist_api_python.api import TodoistAPI
except ImportError:
    raise ImportError("`todoist-api-python` not installed. Please install using `pip install todoist-api-python`")


class TodoistTools(Toolkit):
    """A toolkit for interacting with Todoist tasks and projects."""

    def __init__(
        self,
        api_token: Optional[str] = None,
        **kwargs,
    ):
        """Initialize the Todoist toolkit.

        Args:
            api_token: Optional Todoist API token. If not provided, will look for TODOIST_API_TOKEN env var
        """
        self.api_token = api_token or getenv("TODOIST_API_TOKEN")
        if not self.api_token:
            raise ValueError("TODOIST_API_TOKEN not set. Please set the TODOIST_API_TOKEN environment variable.")

        self.api = TodoistAPI(self.api_token)

        tools: List[Any] = [
            self.create_task,
            self.get_task,
            self.update_task,
            self.close_task,
            self.delete_task,
            self.get_active_tasks,
            self.get_projects,
        ]

        super().__init__(name="todoist", tools=tools, **kwargs)

    @staticmethod
    def _flatten_pages(pages: Any) -> List[Any]:
        """Flatten the paginated results returned by the Todoist client.

        `todoist-api-python` >= 3 returns an ``Iterator[list[T]]`` (one list per page),
        while older versions (and hand-written mocks) may return a flat list of items.
        ``None`` and empty iterators are treated as "no items".

        Args:
            pages: Paginated (or flat) result of a `TodoistAPI` list endpoint.

        Returns:
            List[Any]: A flat list of the items from every page.
        """
        if pages is None:
            return []

        items: List[Any] = []
        for page in pages:
            if isinstance(page, list):
                items.extend(page)
            else:
                # Already flat (todoist-api-python < 3, or a plain item).
                items.append(page)
        return items

    def _task_to_dict(self, task: Any) -> Dict[str, Any]:
        """Convert a Todoist task to a dictionary with proper typing.

        Attribute names differ between major versions of `todoist-api-python`
        (e.g. ``child_order`` -> ``order``, ``added_at`` -> ``created_at``), so lookups
        fall back gracefully instead of raising ``AttributeError``.
        """
        task_dict: Dict[str, Any] = {
            "id": getattr(task, "id", None),
            "content": getattr(task, "content", None),
            "description": getattr(task, "description", None),
            "project_id": getattr(task, "project_id", None),
            "section_id": getattr(task, "section_id", None),
            "parent_id": getattr(task, "parent_id", None),
            "order": getattr(task, "order", getattr(task, "child_order", None)),
            "priority": getattr(task, "priority", None),
            "url": getattr(task, "url", None),
            "creator_id": getattr(task, "creator_id", getattr(task, "added_by_uid", None)),
            "created_at": getattr(task, "created_at", getattr(task, "added_at", None)),
            "labels": getattr(task, "labels", None) or [],
        }
        comment_count = getattr(task, "comment_count", None)
        if comment_count is not None:
            task_dict["comment_count"] = comment_count

        due = getattr(task, "due", None)
        if due:
            task_dict["due"] = {
                "date": getattr(due, "date", None),
                "string": getattr(due, "string", None),
                "lang": getattr(due, "lang", None),
                "is_recurring": getattr(due, "is_recurring", None),
                "timezone": getattr(due, "timezone", None),
            }
        return task_dict

    @staticmethod
    def _project_to_dict(project: Any) -> Dict[str, Any]:
        """Convert a Todoist project to a plain dictionary.

        Real `todoist-api-python` projects are dataclasses exposing ``to_dict()``; mocks
        may only carry a ``__dict__``. Anything else is reduced to id/name.
        """
        to_dict = getattr(project, "to_dict", None)
        if callable(to_dict):
            try:
                data = to_dict()
            except Exception:
                data = None
            if isinstance(data, dict):
                return data

        project_dict = getattr(project, "__dict__", None)
        if isinstance(project_dict, dict):
            return dict(project_dict)

        return {"id": getattr(project, "id", None), "name": getattr(project, "name", None)}

    @staticmethod
    def _parse_due_date(value: Any) -> date:
        """Normalise a due date to a ``datetime.date`` for `todoist-api-python` >= 3.

        Args:
            value: A ``YYYY-MM-DD`` string or an already parsed ``date``.

        Returns:
            date: The parsed due date.
        """
        if isinstance(value, datetime):
            return value.date()
        if isinstance(value, date):
            return value
        if isinstance(value, str):
            return date.fromisoformat(value.strip())
        raise ValueError(f"Invalid due_date: {value!r}. Expected a 'YYYY-MM-DD' string or a date.")

    @staticmethod
    def _parse_due_datetime(value: Any) -> datetime:
        """Normalise a due datetime to a ``datetime.datetime`` for `todoist-api-python` >= 3.

        Args:
            value: An ISO 8601 / RFC 3339 string (a trailing ``Z`` is accepted) or an
                already parsed ``datetime``.

        Returns:
            datetime: The parsed due datetime.
        """
        if isinstance(value, datetime):
            return value
        if isinstance(value, str):
            text = value.strip()
            if text.endswith(("Z", "z")):
                text = f"{text[:-1]}+00:00"
            return datetime.fromisoformat(text)
        raise ValueError(f"Invalid due_datetime: {value!r}. Expected an ISO 8601 string or a datetime.")

    def create_task(
        self,
        content: str,
        project_id: Optional[str] = None,
        due_string: Optional[str] = None,
        priority: Optional[int] = None,
        labels: Optional[List[str]] = None,
    ) -> str:
        """
        Create a new task in Todoist.

        Args:
            content: The task content/description
            project_id: Optional ID of the project to add the task to
            due_string: Optional due date in natural language (e.g., "tomorrow at 12:00")
            priority: Optional priority level (1-4, where 4 is highest)
            labels: Optional list of label names to apply to the task

        Returns:
            str: JSON string containing the created task
        """
        try:
            task = self.api.add_task(
                content=content, project_id=project_id, due_string=due_string, priority=priority, labels=labels or []
            )
            # Convert task to a dictionary and handle the Due object
            task_dict = self._task_to_dict(task)
            return json.dumps(task_dict, default=str)
        except Exception as e:
            logger.exception("Failed to create task")
            return json.dumps({"error": str(e)})

    def get_task(self, task_id: str) -> str:
        """Get a specific task by ID."""
        try:
            task = self.api.get_task(task_id)
            task_dict = self._task_to_dict(task)
            return json.dumps(task_dict, default=str)
        except Exception as e:
            logger.exception("Failed to get task")
            return json.dumps({"error": str(e)})

    def update_task(
        self,
        task_id: str,
        content: Optional[str] = None,
        description: Optional[str] = None,
        labels: Optional[List[str]] = None,
        priority: Optional[int] = None,
        due_string: Optional[str] = None,
        due_date: Optional[str] = None,
        due_datetime: Optional[str] = None,
        due_lang: Optional[str] = None,
        assignee_id: Optional[str] = None,
        section_id: Optional[str] = None,
    ) -> str:
        """
        Update an existing task with the specified parameters.

        Args:
            task_id: The ID of the task to update
            content: The task content/name
            description: The task description
            labels: Array of label names
            priority: Task priority from 1 (normal) to 4 (urgent)
            due_string: Human readable date ("next Monday", "tomorrow", etc)
            due_date: Specific date in YYYY-MM-DD format
            due_datetime: Specific date and time in RFC3339 format
            due_lang: 2-letter code specifying language of due_string ("en", "fr", etc)
            assignee_id: The responsible user ID
            section_id: ID of the section to move task to

        Returns:
            str: JSON string containing success status or error message
        """
        try:
            # Build updates dictionary with only provided parameters
            updates: Dict[str, Any] = {}
            if content is not None:
                updates["content"] = content
            if description is not None:
                updates["description"] = description
            if labels is not None:
                updates["labels"] = labels
            if priority is not None:
                updates["priority"] = priority
            if due_string is not None:
                updates["due_string"] = due_string
            if due_date is not None:
                # todoist-api-python >= 3 expects a date object, not a string.
                updates["due_date"] = self._parse_due_date(due_date)
            if due_datetime is not None:
                # todoist-api-python >= 3 expects a datetime object, not a string.
                updates["due_datetime"] = self._parse_due_datetime(due_datetime)
            if due_lang is not None:
                updates["due_lang"] = due_lang
            if assignee_id is not None:
                updates["assignee_id"] = assignee_id
            if section_id is not None:
                updates["section_id"] = section_id

            # todoist-api-python >= 3 returns the updated Task (older versions return a bool).
            result = self.api.update_task(task_id=task_id, **updates)
            success = result if isinstance(result, bool) else result is not None
            return json.dumps({"success": success})
        except Exception as e:
            error_msg = str(e)
            log_error(f"Failed to update task: {error_msg}")
            return json.dumps({"error": error_msg})

    def close_task(self, task_id: str) -> str:
        """Mark a task as completed."""
        try:
            success = self.api.complete_task(task_id)
            return json.dumps({"success": success})
        except Exception as e:
            logger.exception("Failed to close task")
            return json.dumps({"error": str(e)})

    def delete_task(self, task_id: str) -> str:
        """Delete a task."""
        try:
            success = self.api.delete_task(task_id)
            return json.dumps({"success": success})
        except Exception as e:
            logger.exception("Failed to delete task")
            return json.dumps({"error": str(e)})

    def get_active_tasks(self) -> str:
        """Get all active (not completed) tasks."""
        try:
            tasks = self._flatten_pages(self.api.get_tasks())
            return json.dumps([self._task_to_dict(task) for task in tasks], default=str)
        except Exception as e:
            logger.exception("Failed to get active tasks")
            return json.dumps({"error": str(e)})

    def get_projects(self) -> str:
        """Get all projects."""
        try:
            projects = self._flatten_pages(self.api.get_projects())
            return json.dumps([self._project_to_dict(project) for project in projects], default=str)
        except Exception as e:
            logger.exception("Failed to get projects")
            return json.dumps({"error": str(e)})
