"""Regression tests for the Streamlit CrewAI event listener."""

from types import SimpleNamespace
import threading
import unittest
from unittest import mock

from crewai.events.types.llm_events import LLMStreamChunkEvent

import app
from app import StreamlitStreamListener


class FakeEventBus:
    def __init__(self):
        self.handlers = {}
        self.dependencies_validated = False

    def on(self, event_type):
        def register(handler):
            self.handlers.setdefault(event_type, []).append(handler)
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
    def test_worker_events_are_rendered_only_from_the_script_thread(self):
        event_bus = FakeEventBus()
        stream_container = FakeContainer()

        with mock.patch(
            "crewai.events.base_event_listener.crewai_event_bus", event_bus
        ):
            listener = StreamlitStreamListener()

        self.assertTrue(event_bus.dependencies_validated)
        self.assertEqual(10, len(event_bus.handlers))

        handler = event_bus.handlers[LLMStreamChunkEvent][0]
        with listener.session(stream_container):
            worker = threading.Thread(
                target=lambda: (
                    handler(None, SimpleNamespace(chunk="hello")),
                    handler(None, SimpleNamespace(chunk=" world")),
                )
            )
            worker.start()
            worker.join()

            self.assertEqual([], stream_container.values)
            listener.render_pending()

        self.assertEqual("hello world", listener.accumulated_text)
        self.assertEqual(["hello world"], stream_container.values)

    def test_singleton_registers_once_and_does_not_reuse_stale_containers(self):
        event_bus = FakeEventBus()
        first = FakeContainer()
        second = FakeContainer()

        with mock.patch(
            "crewai.events.base_event_listener.crewai_event_bus", event_bus
        ):
            with mock.patch.object(app, "_stream_listener", None):
                listener = app.get_stream_listener()
                self.assertIs(listener, app.get_stream_listener())

                handler = event_bus.handlers[LLMStreamChunkEvent][0]
                with listener.session(first):
                    handler(None, SimpleNamespace(chunk="first"))
                    listener.render_pending()
                with listener.session(second):
                    handler(None, SimpleNamespace(chunk="second"))
                    listener.render_pending()

        self.assertEqual(10, sum(map(len, event_bus.handlers.values())))
        self.assertEqual(["first"], first.values)
        self.assertEqual(["second"], second.values)


if __name__ == "__main__":
    unittest.main()
