"""Regression tests for the Streamlit CrewAI event listener."""

from types import SimpleNamespace
import unittest
from unittest import mock

from crewai.events.types.llm_events import LLMStreamChunkEvent

from app import StreamlitStreamListener


class FakeEventBus:
    def __init__(self):
        self.handlers = {}
        self.dependencies_validated = False

    def on(self, event_type):
        def register(handler):
            self.handlers[event_type] = handler
            return handler

        return register

    def validate_dependencies(self):
        self.dependencies_validated = True


class FakeContainer:
    def __init__(self):
        self.values = []

    def markdown(self, value):
        self.values.append(value)


class StreamlitStreamListenerTests(unittest.TestCase):
    def test_initialization_registers_handlers_and_streams_chunks(self):
        event_bus = FakeEventBus()
        stream_container = FakeContainer()

        with mock.patch(
            "crewai.events.base_event_listener.crewai_event_bus", event_bus
        ):
            listener = StreamlitStreamListener(stream_container)

        self.assertTrue(event_bus.dependencies_validated)
        self.assertEqual(10, len(event_bus.handlers))

        handler = event_bus.handlers[LLMStreamChunkEvent]
        handler(None, SimpleNamespace(chunk="hello"))
        handler(None, SimpleNamespace(chunk=" world"))

        self.assertEqual("hello world", listener.accumulated_text)
        self.assertEqual(["hello", "hello world"], stream_container.values)


if __name__ == "__main__":
    unittest.main()
